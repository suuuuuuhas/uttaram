"""Runs the samples through the real Sarvam models. Costs well under a rupee.

    python tests/try_samples.py

It starts one sample every 2.5 seconds, to stay under Sarvam's limit on requests per minute.
"""

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from app import ai, intake  # noqa: E402


def run(sample):
    start = time.time()
    try:
        answers = [{"question": q, "answer": a} for q, a in sample.get("answers", [])]
        result = intake.assist(sample["say"], answers)
    except Exception as error:
        return sample, "failed", type(error).__name__, [], time.time() - start
    seconds = time.time() - start
    if result["step"] == "emergency":
        return sample, "emergency", "", [], seconds
    said_in = ai._script(sample["say"])
    for text in [result["question"], result["summary"]]:
        if ai._script(text) not in (said_in, ""):
            print(f"WRONG LANGUAGE  {sample['say']}\n    {text}")
    return (
        sample,
        result["office"]["category"],
        result["complaint"],
        ai.faults(
            str([sample["say"], *sample.get("answers", [])]), result["complaint"], result["summary"]
        ),
        seconds,
    )


samples = yaml.safe_load(Path(__file__).with_name("samples.yaml").read_text(encoding="utf-8"))
with ThreadPoolExecutor(6) as pool:
    waiting = []
    for sample in samples:
        waiting.append(pool.submit(run, sample))
        time.sleep(2.5)
    results = [job.result() for job in waiting]

wrong = [r for r in results if r[1] not in r[0]["want"]]
doubtful = [r for r in results if r[3]]
lost = [
    (r, group)
    for r in results
    for group in r[0].get("keep", [])
    if not re.search(str(group), r[2], re.I)
]
for sample, got, *_ in wrong:
    print(f"WRONG OFFICE  got {got}, wanted {' or '.join(sample['want'])}: {sample['say']}")
for sample, _, complaint, faults, _ in doubtful:
    print(f"PRISM SAYS: {' '.join(faults)}\n    {sample['say']}\n    {complaint}")
for (sample, _, complaint, *_), group in lost:
    print(f"LOST A FACT ({group})  {sample['say']}\n    {complaint}")
times = sorted(r[4] for r in results)
print(f"\n{len(results) - len(wrong)} of {len(results)} went to the right office")
print(f"{len(doubtful)} complaints Prism still doubts")
print(f"{len(lost)} known facts were lost")
print(f"Typical time {times[len(times) // 2]:.1f}s, slowest {times[-1]:.1f}s")
