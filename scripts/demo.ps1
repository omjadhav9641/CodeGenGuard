param(
    [string]$RepoTarget = "https://github.com/pallets/click"
)

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "      CodeGenGuard End-to-End Prototype Demo" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Target: $RepoTarget`n"

python scripts/test_run.py

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host " Demo completed successfully!" -ForegroundColor Green
Write-Host " Analysis files generated inside data/"
Write-Host " To launch full web experience:"
Write-Host "   1) Backend:  cd backend; uvicorn app.main:app --reload --port 8000"
Write-Host "   2) Frontend: cd frontend; npm run dev"
Write-Host "==========================================================" -ForegroundColor Green
