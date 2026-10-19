@echo off
cd /d "%~dp0"
set PYTHONPATH=src
if exist .env (
  for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do set "%%A=%%B"
)
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -m streamlit run src\agrokontur\ui\app.py --server.address 0.0.0.0 --server.port 8741
) else (
  py -3 -m streamlit run src\agrokontur\ui\app.py --server.address 0.0.0.0 --server.port 8741
)
