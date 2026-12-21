# 原版运行脚本与 SETPAR 全文

这里保留原版的另一组样例，热源位置和参数与 `winter.py` 的入门试验不同。要逐行比较同一组试验，请使用[从原版 LBM 到 python-lbm](from-zero-lbm.md)中的 `winter.py` 和对照速查表。`SETPAR` 中的机器绝对路径已换成示例路径，其他参数按样例保留。把路径换成自己机器上的文件位置后，才能交给原版程序运行。

完整的原版脚本请参阅原版发行资料。

## `linear-run.test.csh`

这个脚本假设基本态 `ncepwin.t42l20` 和强迫文件 `f.t42.grd` 已经准备好。它将积分设置写进 `SYSIN`，调用 T42L20 `tintgr`，再用 `gt2gr` 与 CDO 处理结果。

```{literalinclude} source-files/linear-run.test.csh.txt
:language: csh
```

## `SETPAR`

此样例给基本态生成器和强迫生成器提供输入文件名与参数。`&nmncp` 与 `&nmecm` 是两种气候资料来源的设置，实际运行时按所选数据源使用。`&nmhpr` 和 `&nmvpr` 定义理想强迫的水平和垂直形状。

```{literalinclude} source-files/SETPAR.txt
:language: fortran
```

## 两个文件的分工

`SETPAR` 负责生成或指定输入文件。`linear-run.test.csh` 消费这些已准备好的文件并运行积分。它们不是同一阶段，也不会在每次积分时都重新生成背景态和强迫。

常用字段与 Python 接口的逐项关系见[原版字段映射参考](../reference/original-workflow.md)。按这些输入完成一次试验见[从原版 LBM 到 python-lbm](from-zero-lbm.md)。
