#!/usr/bin/env bash
# CodeGenGuard End-to-End Analysis Demo
set -e

REPO_TARGET=${1:-"https://github.com/pallets/click"}

echo "=========================================================="
echo "      CodeGenGuard End-to-End Prototype Demo"
echo "=========================================================="
echo "Target: $REPO_TARGET"
echo ""

# Execute python test runner
python scripts/test_run.py

echo ""
echo "=========================================================="
echo " Demo completed successfully!"
echo " Analysis files generated inside data/"
echo " To launch full web experience:"
echo "   1) Backend:  cd backend && uvicorn app.main:app --reload --port 8000"
echo "   2) Frontend: cd frontend && npm run dev"
echo "=========================================================="
