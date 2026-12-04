# Windows equivalent of the Makefile. Usage: .\tasks.ps1 <install|dev|test|seed|experiment|demo>
# If script execution is blocked on your machine, run the same thing directly:
#   python scripts\tasks.py <task>

python "$PSScriptRoot\scripts\tasks.py" @args
exit $LASTEXITCODE
