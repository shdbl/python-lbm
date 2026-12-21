# model.basic_state 的 cbs0 和 model.heating 的 out 分别对应这两个输入文件。
cd runs/original
setenv BSFILE ../../shared/ncepwin.t42l20
setenv SFRC ../../shared/heating.grd
# days=30 对应 nmtime。从 1 月 1 日到 31 日零时共 30 天，每 120 分钟检查步长。
# time_step 对应 nmdelt，dissipation 对应 nmhdif、nmdamp 和 nmvdif。
# ddrag 按从地面到模式顶的顺序给出阻尼天数，13*30. 表示连续 13 层各 30 天。
# steady_enabled 和 steady_case 对应 ofrc 和 nsfcs。
# oper=f 从零扰动开始，ofrc=t 持续施加第一组强迫，nmhist 指定各变量的日平均输出。
cat > SYSIN << EOF
 &nmrun run='winter heating' &end
 &nmtime start=0,1,1,0,0,0, end=0,1,31,0,0,0 &end
 &nmdelt delt=40, tunit='MIN', inistp=2, intcal=120 &end
 &nmhdif order=4, tefold=0.5, tunit='DAY' &end
 &nmdamp ddragv=3*1.,5.,15.,13*30.,2*1.,
         ddragd=3*1.,5.,15.,13*30.,2*1.,
         ddragt=3*1.,5.,15.,13*30.,2*1., tunit='DAY' &end
 &nmvdif vdifv=20*1000., vdifd=20*1000., vdift=20*1000. &end
 &nmbtdif tdmpc=0. &end
 &nminit file='$BSFILE', dtbfr=0., dtaftr=0., tunit='DAY' &end
 &nmrstr file='Restart.amat', tintv=1, tunit='MON', overwt=t &end
 &nmfrc oper=f &end
 &nmsfrc fsfrc='$SFRC', ofrc=t, nsfcs=1, fsend=-1,1,30,0,0,0 &end
 &nmchck ocheck=f, ockall=f &end
 &nmdata item='GRZ', file='' &end
 &nmhisd tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='PSI', file='psi', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='CHI', file='chi', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='U', file='u', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='V', file='v', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='OMGF', file='w', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='T', file='t', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='Z', file='z', tintv=1, tavrg=1, tunit='DAY' &end
 &nmhist item='PS', file='p', tintv=1, tavrg=1, tunit='DAY' &end
EOF
