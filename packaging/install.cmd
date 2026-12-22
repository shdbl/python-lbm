@echo off
setlocal
pushd "%~dp0" || exit /b 1
python -c "import sys,platform;sys.exit(0 if sys.platform=='win32' and platform.machine().lower() in ('amd64','x86_64') and sys.maxsize>2**32 and sys.implementation.name=='cpython' and (3,9)<=sys.version_info[:2]<=(3,12) else 1)"
if errorlevel 1 (
    echo Select 64-bit Windows CPython 3.9 to 3.12 before installing python-lbm.
    goto :failed
)
for /f %%V in ('python -c "import sys;print(str(sys.version_info.major)+str(sys.version_info.minor))"') do set "TAG=cp%%V"
python -m pip install --find-links . "python-lbm==0.1.1" "python-lbm-data==0.1.1" || goto :failed
python -m python_lbm native check || goto :failed
python -m python_lbm data verify || goto :failed
popd
exit /b 0
:failed
popd
exit /b 1
