"""HHH evaluation (ADR 0082): Helpful, Honest and Harmless, graded per execution.

One execution is one investigation round: the briefing, every look-up, every decision draft and
the final recommendation. Code answers what it can prove; one judge call per sampled execution
answers the rest; the scoring engine turns the 18 answers into pillar results.

Pure: no model, no database. The judge lives in `modules/reasoning/llm/hhh_judge.py` and the
online and offline wiring in `api/hhh_eval.py`.
"""
