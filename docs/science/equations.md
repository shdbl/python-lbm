# 方程与数值离散

本页给出 `python_lbm` 干动力核心实际使用的方程、坐标定义、谱变换和离散步骤。符号与 `python_lbm/dynamics.py`、`python_lbm/integrator.py`、`python_lbm/vertical.py`、`python_lbm/spectral.py` 中的实现对应。

## 符号与基本分解

取球面经度 λ、纬度 φ，令 $\mu=\sin\phi$。模式把总场写成基本态加扰动：

| 符号 | 含义 | 单位 |
|---|---|---|
| $U,V$ | 基本态纬向、经向风 | m s⁻¹ |
| $T_b,p_{s,b},q_b$ | 基本态温度、地面气压、比湿 | K, hPa, kg kg⁻¹ |
| $u,v,T,p,q$ | 扰动风、温度、地面气压、比湿 | m s⁻¹, K, hPa, kg kg⁻¹ |
| $\zeta,D$ | 扰动相对涡度与散度 | s⁻¹ |
| $\zeta_b,D_b$ | 基本态相对涡度与散度 | s⁻¹ |
| $\delta\ln p_s$ | $\ln[(p_{s,b}+p)/p_{s,b}]$，即 $\ln(p_s/p_{s,b})$ | 1 |

模式数组的层序自下而上（第 0 层近地面，第 19 层模式顶），最后两轴为 `(lat, lon)`，形状 `(64, 128)`，纬度由北到南。为与代码一致，扰动场在公式中写作 $u,v,T,p,q$；强调线性化时也写作 $u',v',T',p',q'$，两者相同。状态变量 $p$ 是地面气压的扰动（与 `State.p` 相同），总地面气压记为 $p_s=p_{s,b}+p$；强迫场中的 `p` 是对数地面气压倾向，单位为 s⁻¹。

虚温使用

$$
T_{v,b}=T_b(1+\epsilon_{vt}q_b),\qquad
T_v'=T'+\epsilon_{vt}(T'q_b+T_b q'),
\qquad \epsilon_{vt}=\frac{R_v}{R_d}-1 .
$$

默认 $R_d=287.0400085449219$、$R_v=461.0$、$\epsilon_{vt}=0.60604788975908$。`VerticalProfile.virtual` 只保留上述线性项，不计算 $T'q'$ 乘积。

## 水平谱变换

水平表示使用 T42 三角截断：

| 对象 | 约定 |
|---|---|
| 纬向波数 | $m=0,\ldots,42$，共 43 组 |
| 总波数 | 每组 $n=m,\ldots,42$，组内长度 $43-m$ |
| 标量系数 | $c_{m,n}$ 按 `m` 分组；重建时负波数取共轭 |
| 纬度积分 | 64 点 Gauss–Legendre 节点，权重 `dμ/2` |
| 经度变换 | 128 点负指数 FFT，归一化 `1/128` |
| 球谐基 | $P_n^m(\mu)$，$P_0^0=1$，无 Condon–Shortley 相位，固定 $m$ 正交归一 |

`ScalarT42.analysis` 先对每行做 `rfft(..., norm="forward")`，乘 Gauss 权重，再与基函数矩阵相乘；`synthesis` 重建复数谱列后做 `irfft(..., n=128, norm="forward")`。基函数按

$$
P_m^m(\mu)=\prod_{k=1}^{m}\sqrt{\frac{2k+1}{2k}}\,(1-\mu^2)^{m/2},
$$

$$
\frac{1}{e_n}P_n^m(\mu)-\frac{\mu P_{n-1}^m(\mu)}{e_n}
+\frac{e_{n-1}}{e_n}P_{n-2}^m(\mu)=0,
\qquad e_n=\sqrt{\frac{n^2-m^2}{4n^2-1}}
$$

构造，其中 $P_{m-1}^m=0$。与代码实现一致，`analysis`/`synthesis` 不改变场的物理单位。

向量场从格点 `(u, v)` 投影到相对涡度和散度：

$$
\zeta=\frac{\partial v}{\partial x}-\frac{\partial u}{\partial y},\qquad
D=\frac{\partial u}{\partial x}+\frac{\partial v}{\partial y},
$$

$x$ 为东向、$y$ 为北向。`VectorT42` 的谱导数矩阵为

$$
\frac{\partial}{\partial x}\longleftrightarrow \frac{i m}{a\cos\phi},
\qquad
\frac{\partial}{\partial y}\longleftrightarrow
\frac{1}{a\cos\phi}\frac{\partial}{\partial\phi}
=\frac{\cos\phi}{a}\frac{\partial}{\partial\mu},
$$

并采用分部积分投影：`analyze_wind` 对 $u,v$ 的谱系数分别乘 $y$、$x$ 导数基后相加/相减，得到 $\zeta,D$；反演时由 `wind` 计算

$$
u=\frac{\partial\chi}{\partial x}-\frac{\partial\psi}{\partial y},\qquad
v=\frac{\partial\chi}{\partial y}+\frac{\partial\psi}{\partial x},
\qquad
\Delta\psi=\zeta,\quad \Delta\chi=D .
$$

拉普拉斯特征值为 $-n(n+1)/a^2$，逆算子把零模态设为 0。`a` 取每试验的 `constants.er`，默认 6,370,000 m；这与原版 `zcpar.F` 的 ER 及历史 SYSOUT 一致。

## 动量倾向

在 `Dynamics.tendency` 中，格点动量倾向先按分量计算；`U,V` 为基本态风，`u,v` 为扰动风，`ζ_b` 为基本态相对涡度。令 $\eta_b=\zeta_b+f$，$f=2\Omega\mu$，$\Omega=2\pi/L_{\rm day}$，$L_{\rm day}$ 默认为 86,400 s，可由 `integrate.day_length_seconds` 改写。代码使用的分量倾向为

$$
\begin{aligned}
R_u ={}& v\,\eta_b + V\,\zeta
-c_p S_\kappa\left(T_v'\,\partial_x\ln p_{s,b}
+\widetilde T_{v,b}\,\partial_x\delta\ln p_s\right)
+C_\sigma(U,\dot\sigma')+C_\sigma(u,\dot\sigma_b),\\
R_v ={}&-u\,\eta_b - U\,\zeta
-c_p S_\kappa\left(T_v'\,\partial_y\ln p_{s,b}
+\widetilde T_{v,b}\,\partial_y\delta\ln p_s\right)
+C_\sigma(V,\dot\sigma')+C_\sigma(v,\dot\sigma_b),
\end{aligned}
$$

其中

- $\widetilde T_{v,b}=T_{v,b}-\overline{T_b}$，$\overline{T_b}$ 是基本态温度的全球平均（代码字段 `tvbar`）；
- $\widetilde T_b=T_b-\overline{T_b}$（代码字段 `btbar`）；温度通量使用 $\widetilde T_b$，不是 $\widetilde T_{v,b}$；
- $S_\kappa$ 是逐层的无量纲系数，默认值由 `vertical.py` 的 `SKAPPA` 给出，$c_p S_\kappa$ 将温度乘子换算成 m² s⁻² K⁻¹；
- $C_\sigma(x,\dot\sigma)$ 是 σ 方向的中心差分垂直平流算子，离散定义见下节。

对 `(R_u, R_v)` 做涡度/散度分析，再在散度倾向中扣除动能与位势项：

$$
K_e=\Phi(T_v'-T')+uU+vV,\qquad
R_D\leftarrow R_D-\mathcal{A}(\Delta K_e),
$$

$\mathcal{A}$ 表示谱分析，$\Phi$ 是 `vertical.geopotential` 的垂向积分算子；`profile.geopotential` 对 `(T_v'-T')` 的作用对应原版 `WHYDRO`/`QHYDRO` 的位势换算。强迫的涡度/散度倾向 $(F_\zeta,F_D)$ 在谱空间加到分析后的 $R_\zeta,R_D$ 上。

动能项中的 $uU+vV$ 和 $T_v'-T'$ 对应 `ke = geopotential(tv - a.t) + a.u*b.u + a.v*b.v`；散度修正对应 `dynamics.py` 中 `wd = [y - lap for y, lap in zip(wd, s.laplacian(s.analysis(ke)))]`。因此上面给出的 $R_u,R_v$ 是**进入谱投影前**的显式倾向，不包含扩散、Rayleigh 和强迫。

## 连续方程与 σ 垂直速度

σ 坐标连续方程的实现分两步。先定义水平通量散度与对数地面气压平流：

$$
A=u\,\partial_x\ln p_{s,b}+U\,\partial_x\delta\ln p_s
+v\,\partial_y\ln p_{s,b}+V\,\partial_y\delta\ln p_s,
\qquad
\Phi_k=D_k+A_k,
$$

再令 $k=0,\ldots,19$ 为自下而上的模式层，$H_j$ 为 21 个半层边界（$H_0=1$、$H_{20}=0$），$\Delta\sigma_k=H_k-H_{k+1}$。垂向累积定义为

$$
I_k=\sum_{j=k}^{19}\Delta\sigma_j\Phi_j\ (k=0,\ldots,19),\qquad I_{20}=0,
$$

$$
\dot\sigma_b=H_b I_0-I_b\quad(b=0,\ldots,19),\qquad \dot\sigma_{20}=0,
\qquad \left.\frac{\partial\ln p_s}{\partial t}\right|_{\rm expl}=-I_0 .
$$

`Dynamics.tendency` 中对数地面气压的显式倾向 $R_p$ 为

$$
R_p=-I_0+\sum_{k=0}^{19}\Delta\sigma_k D_k+F_p,
$$

随后在 `Stepper.advance_spectral` 中与半隐式散度项合并：

$$
p^{n+1}=p^{n-1}+2\Delta t\left(R_p-\sum_{k=0}^{19}\Delta\sigma_k \bar D_k\right),
$$

其中 $\bar D$ 是下面方程解出的 $D$ 的半隐式值（代码变量 `mean`），$F_p$ 是强迫的对数地面气压倾向。这个写法对应代码；不要把 $R_p$ 单独解释为最终的 $\partial_t\delta\ln p_s$。

σ 垂直平流算子 `centered` 对任意 20 层场 $x$ 和 21 个半层速度 $\dot\sigma$ 的作用为

$$
\begin{aligned}
f_k&=\tfrac12\left(x_{k+1}-x_k\right)\dot\sigma_{k+1},\qquad k=0,\ldots,18,\\
[C_\sigma(x,\dot\sigma)]_0&=\frac{f_0}{\Delta\sigma_0},\\
[C_\sigma(x,\dot\sigma)]_k&=\frac{f_{k-1}+f_k}{\Delta\sigma_k},\qquad k=1,\ldots,18,\\
[C_\sigma(x,\dot\sigma)]_{19}&=\frac{f_{18}}{\Delta\sigma_{19}}.
\end{aligned}
$$

这里 $\dot\sigma$ 的索引按代码的 21 个半层边界；`centered` 在模式内部用 `sigma_dot[1:-1]` 与 20 层场的层间差配对。基本态 σ 速度 $\dot\sigma_b$ 由基本态散度和基本态水平平流用同一公式计算。

## 温度与比湿倾向

温度倾向由两部分 `thermal` 算子、隐式温度矩阵和通量形式的水平输送组成。记 `thermal(t, tv, flow)` 的参数分别为被平流的温度场、虚温场和 `Column` 流场对象。在代码中其离散计算为（索引从 0 开始）：

$$
\operatorname{mid}_k={\rm ATF}_{k+1}t_{k+1}+{\rm BTF}_k t_k,
\qquad k=0,\ldots,18,
$$

$$
\mathcal{T}(t,t_v,\text{flow})=
-\alpha\,t_v\,I
+\frac{1}{\Delta\sigma}\left[
-\delta_{k>0}\,(\operatorname{mid}_{k-1}-t_k)\dot\sigma_k
-\delta_{k<19}\,(t_k-\operatorname{mid}_k)\dot\sigma_{k+1}
-\delta_{k<19}\,\beta_k\,t_{v,k}\,I_{k+1}
\right]
+{\rm SKAPPA}_k\,t_{v,k}\,\mathrm{adv},
$$

其中 $\delta$ 表示对应层是否存在；$\mathcal{T}$ 中 `adv` 是列对象的 `adv`（即上面的 $A$），$I$ 是 `flow.integral`，$\dot\sigma$ 是 `flow.sigma_dot`。垂直结构系数定义为

$$
\alpha_k=\left(\frac{H_k}{\sigma_k}\right)^\kappa-1,
\qquad
\beta_k=1-\left(\frac{H_{k+1}}{\sigma_k}\right)^\kappa,
\qquad
{\rm SKAPPA}_k=\frac{H_k\alpha_k+H_{k+1}\beta_k}{\Delta\sigma_k},
$$

$$
{\rm ATF}_k=\frac{\alpha_k}{1-(\sigma_k/\sigma_{k-1})^\kappa},\quad
{\rm BTF}_k=\frac{\beta_k}{(\sigma_{k-1}/\sigma_k)^\kappa-1},
$$

边界 ${\rm ATF}_0=0$、${\rm BTF}_{19}=0$，并沿用原版把 `ATF[19]` 与 `BTF[18]` 置为 0.5 的约定（`vertical.py:56-58`）。$\sigma_k$ 由半层和 $H_k$ 按

$$
\sigma_k=
\left[
-\frac{H_{k+1}^{1+\kappa}-H_k^{1+\kappa}}
{\Delta\sigma_k(1+\kappa)}
\right]^{1/\kappa},
\qquad H_k={\rm HALF}[k]
$$

构造。默认 $\kappa=R_d/c_p=0.2857256774045853$，底层/顶层 $\sigma$ 分别约为 0.994997/0.008299。

下表列出模式默认 20 层的完整垂直坐标（索引 0 为近地面，19 为模式顶），并给出 `model_formula`（`python_lbm.vertical.SIG`）与气候态插值/气压层加热使用的 `classic_sig20`（`ncepsbs`/`ecmsbs` 中的 `SIG20`，有效数字 5–6 位）：

| 层索引 $k$ | 半层下界 $H_k$ | 半层上界 $H_{k+1}$ | `model_formula` ($\sigma_k$) | `classic_sig20` | 默认输出气压层 (hPa) |
|---:|---:|---:|---:|---:|---:|
| 0 | 1.00 | 0.99 | 0.99499701 | 0.99500 | 1000 |
| 1 | 0.99 | 0.97 | 0.97998787 | 0.97999 | 950 |
| 2 | 0.97 | 0.93 | 0.94994989 | 0.94995 | 900 |
| 3 | 0.93 | 0.87 | 0.89988094 | 0.89988 | 850 |
| 4 | 0.87 | 0.79 | 0.82977043 | 0.82977 | 700 |
| 5 | 0.79 | 0.70 | 0.74467620 | 0.74468 | 600 |
| 6 | 0.70 | 0.60 | 0.64954162 | 0.64954 | 500 |
| 7 | 0.60 | 0.50 | 0.54945804 | 0.54946 | 400 |
| 8 | 0.50 | 0.41 | 0.45446919 | 0.45447 | 300 |
| 9 | 0.41 | 0.33 | 0.36948406 | 0.36948 | 250 |
| 10 | 0.33 | 0.26 | 0.29450433 | 0.29450 | 200 |
| 11 | 0.26 | 0.20 | 0.22953265 | 0.22953 | 150 |
| 12 | 0.20 | 0.15 | 0.17457318 | 0.17457 | 100 |
| 13 | 0.15 | 0.10 | 0.12440017 | 0.12440 | 70 |
| 14 | 0.10 | 0.07 | 0.08468299 | 0.0846830 | 50 |
| 15 | 0.07 | 0.05 | 0.05980053 | 0.0598005 | 30 |
| 16 | 0.05 | 0.04 | 0.04493371 | 0.0449337 | 20 |
| 17 | 0.04 | 0.03 | 0.03491463 | 0.0349146 | 10 |
| 18 | 0.03 | 0.02 | 0.02488003 | 0.0248800 | 7 |
| 19 | 0.02 | 0.00 | 0.00829901 | 0.00829901 | 5 |

两组 σ 值最大相对差约 $1.8 \times 10^{-5}$，在强迫转换中仍作为两套显式约定严格区分。默认输出气压层仅在后处理阶段使用，本身并非 σ 层对应的等价气压。

完整的谱空间温度倾向写成

$$
R_T=\mathcal{A}\left(T'\,D_b+\mathcal{T}(T',T_v',\text{flow}_b)
+\mathcal{T}(T_b,T_{v,b},\text{flow}')+{\bf t}_{\rm mtx}D'\right)
-\mathcal{D}_h\!\left(u'\widetilde T_b+U T',\,
v'\widetilde T_b+V T'\right)+F_T,
$$

其中 $\mathcal{A}$ 为谱分析，$\mathcal{D}_h$ 是对水平通量散度的谱投影，$\mathbf t_{\rm mtx}$ 是 `vertical.Implicit` 的 `tmtx`，$F_T$ 是温度强迫（K s⁻¹）。代码通过 `transport_terms` 同时计算通量的谱分析、水平散度投影和 `x*bd + local + ref*d` 三项；上式中的 $T'D_b$ 与 $\widetilde T_bD'$ 分别来自 `x*self.bd` 和 `ref*d`。这不是额外的物理项，而是把线性化通量写成谱空间通量形式时的基本态/扰动散度贡献。

比湿是单一被动示踪物（`q`），没有凝结/蒸发源项。其倾向与温度同样通过 `transport_terms` 构造：

$$
R_q=\mathcal{A}\left(q'\,D_b+C_\sigma(q_b,\dot\sigma')
+C_\sigma(q',\dot\sigma_b)+F_q\right)
-\mathcal{D}_h\!\left(u'q_b+U q',\,v'q_b+V q'\right),
$$

其中 $C_\sigma$ 是上面的 σ 垂直平流算子；`q` 也进入虚温。当前 `OQPDIF` 只处理这一单一 `q`，没有原版 `NTXX=NTR` 的多示踪物循环。

## 时间离散与半隐式求解

`Stepper.advance_spectral` 对每个纬向波数 $m$ 独立求解。设 $z$ 为扰动涡度谱、$d$ 为散度谱、$t$ 为温度谱、$p$ 为对数地面气压扰动谱、$q$ 为比湿谱（均对应当前时间层 `old`），$r_z,r_d,r_t,r_p,r_q$ 为显式倾向谱（`tendency` 的输出），$\Delta t$ 为当前步长。令

$$
\alpha_T=1+2\Delta t\,R_T,\qquad
\alpha_D=1+2\Delta t\,R_D,\qquad
\alpha_q=1+2\Delta t\,R_q,
$$

其中 $R_\bullet$ 是有效线性率（水平扩散、逐层拖曳、Rayleigh 等；见下节）。先求

$$
\begin{aligned}
t^*&=t(1+\Delta t R_T)+\Delta t r_t,\\
\Phi&=W t^*+\alpha_T G_g\,(p+\Delta t r_p),\\
R_{\rm rhs}&=\alpha_T\left[(1+\Delta t R_D)d+\Delta t r_d\right]
-\Delta t L\,\Phi,
\end{aligned}
$$

其中 $W$ 是 `profile.ww`，$G_g$ 是 `Implicit.gg` 的逐层对角阵，$L_n=-n(n+1)/a^2$ 是拉普拉斯特征值对角阵。解线性系统

$$
\left[(\alpha_D\alpha_T)I-\Delta t^2 L
\left(W_{\rm mtx}+\alpha_T G_{\rm cmtx}\right)\right]\bar D=R_{\rm rhs},
$$

得到半隐式散度 $\bar D$（代码 `mean`；矩阵在 `matrices` 中预分解并按 `dt` 缓存）。随后

$$
\begin{aligned}
z^{n+1}&=\frac{z+2\Delta t r_z}{1+2\Delta t R_V},\\
d^{n+1}&=2\bar D-d,\\
t^{n+1}&=\frac{t+2\Delta t(r_t-\mathbf t_{\rm mtx}\bar D)}{\alpha_T},\\
p^{n+1}&=p+2\Delta t\left(r_p-\sum_k\Delta\sigma_k\bar D_k\right),\\
q^{n+1}&=\frac{q+2\Delta t r_q}{1+2\Delta t R_q}.
\end{aligned}
$$

`matrices` 中实际矩阵为

$$
M=(\alpha_D\alpha_T)I-\Delta t^2 L
\left(\mathrm{whmtx}+\alpha_T\,\mathrm{gcmtx}\right),
$$

其中 `whmtx = ww @ tmtx`、`gcmtx = outer(gg, ds)`；代码把 $M$ 求逆得到 `solve`。`whmtx` 与 `gcmtx` 的符号和定义见 `vertical.py:130-137`。`R_T,R_D,R_q` 在代码中分别是 `rate_t`, `rate_d`, `rate_q` 加上对应变量扩散/拖曳后的有效率；$R_V$ 来自 `rate_z` 与有效涡度阻尼。这里的 $R_V$ 记法只表示涡度更新中的分母系数，避免与温度/散度率混淆。

固定步长时 $\Delta t$ 取 `time_step.delt` 换算的秒数；自适应时按 `TimeControl`：

$$
\lim=\frac{\text{safer}\,ER}{42\max(\text{speed},1)},\qquad
\text{speed}=\max|(u,v)|.
$$

若 $\lim>\Delta t_{\rm nominal}$ 或 `intcal<=0`，取标称步长；否则从
`boundary/divisor`（`divisor = int(boundary/limit)+1`）向下寻找不小于 `dtmin` 且接近 `dtmin` 整数倍的候选值；默认 `delt=40 min`、`inistp=2`、`intcal=120 min`、`dtmin=1 min`、`dtlcm=60 min`、`safer=0.8`。启动阶段执行 `inistp` 步，每步按 $2^{-(inistp-step+1)}$ 缩小，并且启动步不推进模型时钟；启动阶段不施加时间滤波。`clock_offset` 用于把模式起点对齐到日历相位，`TimeControl.check_index = floor((clock+offset)/interval)`。

时间滤波在非启动步执行。设 `tfil` 为 $f\in[0,0.5)$，令

$$
\beta=\frac{f}{1-f},\qquad \alpha=1-\beta,\qquad
B^{n}= \beta B^{n-1}+\alpha A^{n},
$$

其中 $A^{n}$ 是刚算出的新时间层，$B$ 是留给下一时间层的“旧”状态。代码对 `previous` 逐数组计算并保留形状处理；默认 `tfil=0.05`。原版在第二条滤波调用处是注释掉的，Python 只实现实际启用的一条。

## 扩散、拖曳与 Rayleigh

水平扩散率由谱阶数、最短波衰减时间和逐层覆盖共同决定。令

$$
b_n=\frac{n(n+1)}{42\cdot 43},\qquad
h^{(\text{scalar})}_{n,k}=\frac{b_n^{\lfloor order_k/2\rfloor}}{D_k\,\text{day}},
$$

$D_k$ 来自 `tef*_days`、`tefolk_days`、`tef*_k` 的逐级覆盖，优先级为
标量分变量 → `tefolk` → 逐变量 `tef*K`；`day=86400`。速度场的水平扩散率截断为

$$
h^{(v)}_{n,k}=\max(h^{(\text{scalar})}_{n,k}-h^{(\text{scalar})}_{n,1},0),
$$

即 `horizontal_rates` 中以自下而上第二层（数组索引 1）的值作为阈值。有效率为

$$
R_V=h^{(v)}+r_{\rm ddragv}+r^{(z)}_{\rm Rayleigh},\quad
R_D=h^{(v)}+r_{\rm ddragd}+r^{(d)}_{\rm Rayleigh},\quad
R_T=h^{(T)}+r_{\rm ddragt},\quad
R_Q=h^{(q)}+r_{\rm ddragq},
$$

其中 `ddrag*` 以天为单位，代码取 `1/(days*day)`；不大于 0 时该项为 0。默认 `ddragv/ddragd/ddragt` 为 `(1,1,1,5,15,30,…,30,1,1)` 天（20 层，自下而上），`ddragq=(0,…,0)`；`vdifv/d/t` 默认 1000 天，`vdifq` 默认 0。

Rayleigh 基础廓线（DSETDF）为

$$
r_\lambda(z)=
\begin{cases}
0, & \text{days}\le 0,\\
\dfrac{\max\left(1+\tanh(\arg_k),10^{-20}\right)}
{\text{days}\times 86400}, & \text{days}>0,
\end{cases}
$$

$$
\arg_k=
\begin{cases}
\dfrac{Z_{\rm scl}}{R_{z,\rm scl}}\ln\dfrac{\sigma_{19}}{\sigma_k},
& R_{\rm zofts}\ \text{未给出},\\[4pt]
\dfrac{-Z_{\rm scl}\ln\sigma_k-R_{\rm zofts}}{R_{z,\rm scl}},
& R_{\rm zofts}\ \text{给出},
\end{cases}
$$

`ray0_days=0` 关闭涡度廓线；`ray0d_days=null` 继承 `ray0_days`；`raylei_days` 同时覆盖涡度与散度，`rayled_days` 只覆盖散度。默认 `ray0_days=30`、`ray0d_days=null`、`z_sclh_m=8000`、`rz_sclh_m=7000`、`rzofts_m=null`。代码在 `rayleigh_coefficients` 中返回 `rz,rd,mask_z,mask_d`；在谱系数更新时，$\max$ 与清零由 `RAYSVK/RAYSDK` 对应的掩码控制。

垂直扩散矩阵（`vertical_diffusion`）由

$$
\ell_k^{\rm lower}=\frac{1}{\Delta\sigma_k\,\Delta\sigma_{m,k-1}},\qquad
\ell_k^{\rm upper}=\frac{1}{\Delta\sigma_k\,\Delta\sigma_{m,k+1}},\qquad
c_k=-(\ell_k^{\rm lower}+\ell_k^{\rm upper})
$$

构造，顶层/底层的反射邻居分别令 `lower[-1]` 与 `upper[0]` 等于对应对角元；再除以 `1000*86400` 并按各变量的 `vdif*` 廓线逐层缩放。若某变量所有层的 `vdif>0`，在谱更新后施加 $(I-\Delta t\,D_{\rm vdif})^{-1}$；`z`/`d` 只对 $m$ 对应谱列中 `j=max(0,2-m)` 之后的部分施加，`t`、`q` 直接施加。这里的 20 层 `Δσ` 是 `DS`，`dsm` 是半层间距数组。

风依赖 Rayleigh（`NMHDIF.ORAYCL/RAYCL0`）单独实现。原版 `RAYLC` 在 129 列网格（最后一列复制第一列）上对基本态纬向风 `basic.u` 的临界纬度做计算：沿每个气柱寻找 $U_jU_{j+1}<0$ 的界面，按节点累加

$$
r(\phi)=
\begin{cases}
\dfrac{1}{R_{\rm CL}}, & U<0,\\[4pt]
\displaystyle\sum_{\rm nodes}
\max\left(\dfrac{1-\frac23\tanh^2\left(8(\phi-\phi_{\rm crit})\right)}
{R_{\rm CL}},0\right), & U\ge 0,
\end{cases}
$$

其中 $R_{\rm CL}=RAYCL0\times 86400$。`ALATN` 在原版中同层跨经度列共享（最后遇到该临界纬度的列覆盖），Python 保留这一行为；`G2W` 的 `M=0` 第二槽是 FFT Nyquist/辅助槽，Python 复谱不保留。`WR` 只在 `RAYSVK>0`/`RAYSDK>0` 的层加入 `DIFV`/`DIFD`，`K<=4` 对总波数 $N>0$ 清零，但 $M=0,L=0$ 不清零。目前 `oraycl` 只在 Python 后端生效，C++ 组合会在创建输出前拒绝；完整限制见 [已知限制](known-limitations.md)。

## NMDCOR：p 面扩散修正与摩擦加热

`NMDCOR` 的三个开关默认全为 `.FALSE.`，由 `integrate.dissipation.otpdif/oqpdif/ofrich` 暴露。它们只作用于时间积分后的新 A 态，不改写保留的旧状态；顺序为 OTPDIF → OQPDIF → OFRICH，其中 OTPDIF/OQPDIF 调用 `cordif`、OFRICH 调用 `corfrc`。

### CORDIF

对温度或比湿场 $X$（20 层网格，单位 K 或 kg/kg），使用新时间对数地面气压扰动的谱 $\delta\ln p_s$、有效扩散率 $R_X$ 和当前步长：

$$
S_{m,n,k}=-\left(\delta\ln p_s\right)_{m,n}
R_{X,n,k}\,\sigma_k\,2\Delta t,
\qquad
G_k=\mathcal{S}(S)_k,
$$

其中 $\mathcal{S}$ 是谱合成。随后按自下而上的**原地**顺序更新：

$$
X_k^{new}=X_k-\frac{X_{k^+}-X_{k^-}}{\sigma_{k^+}-\sigma_{k^-}}\,G_k,
\qquad k^+= \min(k+1,19),\quad k^-=\max(k-1,0),
$$

$X_{k^+}$ 使用尚未更新的上层（顶层取自身），$X_{k^-}$ 使用已经更新的下层（底层取自身）。`KMAX==1` 时直接返回，不做修正。`CORDIF` 的 $R_X$ 复用 `DIFT`/`DIFQ` 有效扩散率（含拖曳/Rayleigh）。

### CORFRC

使用新时间涡度/散度谱 $\zeta^+$、$D^+$ 和有效率 $R_V,R_D$：

$$
W_\zeta=-R_V\odot\zeta^+,\qquad W_D=-R_D\odot D^+,
$$

$$
(u_f,v_f)=\operatorname{wind}(W_\zeta,W_D),\qquad
T^{new}=T-\frac{u^+u_f+v^+v_f}{c_p}\,2\Delta t,
$$

其中 `wind` 是从谱涡度/散度反演格点风，$u^+,v^+$ 是新时间层的格点风，$c_p$ 取每试验的 `constants.cp`；`ORAYCL` 打开时 $W_\zeta,W_D$ 的实/虚部使用 `rate + oraycl` 的对应分量。OFRICH 看到的温度是 OTPDIF 更新后的温度；代码不修改调用者传入的谱数组。`OQPDIF` 只覆盖单一 `q`；默认关闭时返回原状态对象。

## 物理常数及其作用位置

`NMPCON` 的六个常数通过 `integrate.constants` 暴露；默认值保留原版单精度字面量提升到双精度的结果：

| 字段 | 默认值 | 使用位置 |
|---|---:|---|
| `cp` | 1004.5999755859375 J kg⁻¹ K⁻¹ | $\kappa$、垂直结构、`gg`、NMDCOR `CORFRC`、C++ 构造器 |
| `rair` | 287.0400085449219 J kg⁻¹ K⁻¹ | $\kappa$、`EPSV`、`EPSVT`、时间控制 |
| `rvap` | 461.0 J kg⁻¹ K⁻¹ | `EPSV`、`EPSVT` |
| `er` | 6,370,000 m | 谱算子半径、拉普拉斯、时间控制安全步长、向量/垂直算子 |
| `grav` | 9.800000190734863 m s⁻² | Python 的 `height()`/`z` 诊断；C++ 仅保存该参数 |
| `el` | 2,500,000 J kg⁻¹ | 仅配置/记录，当前无物理消费者 |

`EPSV=RAIR/RVAP`、`EPSVT=1/EPSV-1` 由 `constants.py` 派生，不可直接写入。`el` 可在配置中记录，但当前动力计算不使用它，也不计算潜热。`grav` 在 Python 仅用于 `height`/`z`，在 C++ 不作为算术输入；`er` 也出现在自适应步长的安全系数中。`day_length_seconds` 只改变科氏参数 $\Omega$，不改变积分时钟的秒换算。

## 气压层插值

后处理对每一列先计算 $\sigma$ 层气压的对数坐标

$$
x_k=\ln(\sigma_k p_s),\qquad k=0,\ldots,19,
$$

目标层 $p_\ell$（hPa）对应 $y_\ell=\ln p_\ell$。对每列找到夹住 $y_\ell$ 的相邻层 $x_j\le y_\ell\le x_{j+1}$（端点通过 `clip` 处理），令

$$
h=x_{j+1}-x_j,\qquad
a=\frac{x_{j+1}-y_\ell}{h},\qquad
b=\frac{y_\ell-x_j}{h}.
$$

线性插值为 $a z_j+b z_{j+1}$；样条插值再加

$$
\frac{h^2}{6}\left[a(a^2-1)u_j+b(b^2-1)u_{j+1}\right],
$$

$u_k$ 是自然三次样条的二阶导数，由三对角递推在 `Pressure.__init__` 中预分解。`gt2gr` 边界在目标层超出模式底层/顶层时分别夹取 `z[0]`/`z[19]`，并把 `target > p_s` 的点置为 `-999`；`spintp` 边界在 float64 权重下按 `B < pressure_bcrit` 置 `-999`（默认 `-1.0`），并使用原版 SPINTP 的外推公式。`pressure_coordinate_name` 只改变元数据标签，不改变 `lev` 维度名。`gt2gr` 原版固定 20 层、不读取 `NMPLEV`/`NMS2PS`；Python 的 `pressure_levels_hpa`、`pressure_interpolation`、`pressure_boundary`、`pressure_bcrit` 是后处理扩展，细节见 [参数参考](../reference/parameters.md)。

## 历史采样与时间标签

历史场在 `HISTAX`/`HSTADD` 路径中采样。设输出窗口的原始时间增量为 $\Delta t$（秒），窗口长度为
$T_{\rm dur}=\sum \Delta t$，有效窗口权重为 $w$。累积时：

- `tavrg>0`：平均值按
  $T_{\rm dur}$ 归一化，累积乘子使用
  $\mathrm{TDELT}\times \mathrm{RFACT}\times\mathrm{FACTH}$，其中
  $\mathrm{TDELT}=\operatorname{NINT}(\Delta t)$；
- `tavrg<=0`：快照/负平均窗口使用
  $\mathrm{RFACT}\times \mathrm{FACTH}$，不把 $\Delta t$ 乘入存储因子。

`square` 在 PSMLT 之后、累积/平均之前作用于场值；PSMLT 对所有启用该开关的场（包括单层 `p`）乘地表气压 `p`。`fact` 是有限实数乘子，原始 `TDUR` 按未舍入的 $\Delta t$ 累计；Gtool 头 `HEAD(25)=NINT(未舍入绝对秒/3600)`，`HEAD(28)=NINT(TDUR/3600)`，`TDUR` 在 `TAVRG>0/≤0` 都累计并在输出/窗口边界清零。`START`/`END` 的六整数日期和负首元素哨兵见[输出文件、历史记录与断点续跑](../user-guide/history-and-output.md)；`END` 之后的记录不输出，Python 不复刻原版 `INDEXH` 符号翻转缺陷。当前实现及边界以 `python_lbm/history.py`、`python_lbm/calendar.py` 以及[已知限制](known-limitations.md)为准。

## 理想强迫分布公式（`make_forcing` / `LBM.heating`）

理想强迫先在 64×128 T42 高斯网格上构造水平分布 $H(\lambda,\phi)$，再乘以 20 层垂直廓线 $V(\sigma_k)$ 并除以日秒数 $S_{2\mathrm{d}}$（默认 `86400` s/day），以 float32 写出强迫 GRD（例如温度强迫单位为 $\mathrm{K\,s^{-1}}$）：

$$
Q_k(\lambda,\phi)=\frac{H(\lambda,\phi)\,V(\sigma_k)}{S_{2\mathrm{d}}}.
$$

- 水平型 `khpr=1`（椭圆线性锥形，对应 `LBM.heating` 默认形状）：设经向周期修正差 $\Delta\lambda$ 为格点经度相对中心 `xcnt`（°E）跨越 0°/360° 接缝后的最小有向距离，则

  $$
  H(\lambda,\phi)=A_h\max\!\left(0,\;1-\sqrt{\left(\frac{\Delta\lambda}{\Delta x}\right)^2+\left(\frac{\phi-\phi_c}{\Delta y}\right)^2}\right),
  $$

  其中 $A_h=\mathrm{hamp}$、$\Delta x=\mathrm{xdil}$、$\Delta y=\mathrm{ydil}$（°），`LBM.heating(radius=(rx, ry))` 即设置 `xdil=rx, ydil=ry`、`hamp=1.0`。
- 水平型 `khpr=2`（纬向均匀带状）：在 $|\phi-\phi_c|\le \Delta y$ 内取 $H=A_h$，其余为 0。
- 水平型 `khpr=5`（二维实测/自定义场）：直接使用传入的 64×128 场（如 `LBM.real_heating`）。
- 垂直廓线 `kvpr`（使用 `vertical.SIG`）：
  - `kvpr=1`（正弦型）：$V(\sigma_k)=A_v\sin(\pi\sigma_k)$；
  - `kvpr=2`（高斯型，对应 `LBM.heating` 默认形状）：

    $$
    V(\sigma_k)=A_v\exp\!\left(-\mathrm{vdil}\,(\sigma_k-\sigma_c)^2\right),
    $$

    其中 $A_v=\mathrm{vamp}$（`amplitude`）、$\sigma_c=\mathrm{vcnt}$（`sigma_peak`）。注意 `vdil` 直接乘在 $(\sigma_k-\sigma_c)^2$ 上（**不是**半宽倒数或标准差）；典型值为 `17`–`20`，若误设过小（如 `0.2`）会得到近乎整层均匀的廓线；
  - `kvpr=3`（整层均匀）：$V(\sigma_k)=A_v$；
  - `kvpr=5`（逐层自定义）：直接使用 20 个系数 `azmannual`（自下而上）。

## 强迫转换中的垂直插值

`sigma_forcing` 处理已经在 σ 层的定常倾向场，要求显式单位；输入布局为 `v20,d20,t20,p1`（或显式 `classic_q`）。`p` 是 s⁻¹ 的对数地面气压倾向。`sigma_convention="model_formula"`（默认）与 `"classic_sig20"` 是两套显式约定，不自动互换。

`pressure_heating` 处理气压层温度倾向 $Q_1$。对每列，把目标 `classic_sig20` 层的气压 $\sigma_k p_s$ 映射到输入压力层之间，在 $\ln p$ 上做分段线性插值；目标压力超出输入范围会拒绝，不夹取；计算用 float64，输出 GRD 为 float32；不施加守恒修正。输入的 $Q_1$ 符号、单位、样本期和回归方法与 `surface_pressure`/`terrain` 均须显式声明或由高层接口记录，转换结果写入 provenance。该转换要求显式坐标和单位，不能替代原版 `mkfrcng` 的 `khpr`/`kvpr` 设计强迫生成。

## 精度与约束

- 参考积分内部使用双精度；历史输出和 GRD 写入为 float32，读取时提升到文献比较所需精度。
- 归档构建把原版单精度常量字面量放入 `REAL*8`；为保持逐位一致，默认 `CP/RAIR/GRAV` 保留提升后的浮点值（见 `constants.py`），而非十进制短值。
- 零平均约束下的拉普拉斯逆解、`RMISS=-999` 哨兵、正负号约定和端点掩膜属于模式接口的一部分；不要在外部预处理中悄悄替换这些规则。
- 修改 `er`、`cp`、`rair`、`rvap` 会改变矩阵、时间步控制或谱算子；当前非默认常数只在集成阶段支持，外围 `basic`/`forcing`/`postprocess` 仍使用默认廓线并在工作流中显式拒绝混合使用。
