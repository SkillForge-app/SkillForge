"""AI-23 live comparison (E22): generate one optimizer candidate and compile both arms.

See README.md in this folder. Run from ai/:

    python -m evaluation.ai23.candidate --source-spec <E15 spec> --rank 4 --out <dir>   # dry run
    python -m evaluation.ai23.candidate ... --live                                      # paid
    python -m evaluation.ai23.candidate ... --from-spec <saved candidate-spec.json>     # offline
"""
