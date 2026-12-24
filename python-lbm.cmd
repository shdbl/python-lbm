@echo off
setlocal
cd /d "%~dp0"
if not defined LBM_PYTHON if exist "D:\Miniconda\envs\keyan\python.exe" set "LBM_PYTHON=D:\Miniconda\envs\keyan\python.exe"
if not defined LBM_PYTHON set "LBM_PYTHON=python"
"%LBM_PYTHON%" -X utf8 -m python_lbm.studio --open --example %*
if errorlevel 1 pause
