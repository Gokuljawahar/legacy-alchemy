"""Stands in for the `claude` program in tests; never the real one.

Records its arguments, working directory and stdin in $STAND_IN_LOG, then acts
as $STAND_IN_MODE says:

  ok        print a JSON result with structured_output and usage
            (`ok` and `error` name the model in `modelUsage`, as documented;
            $STAND_IN_MODEL_USAGE replaces it)
  bare      print a result whose content is in `result`, without usage
  error     print a result with is_error true and usage
  exit_result  print a result with usage, then exit with code 3
  exit      exit with code 3
  garbage   print text that is not JSON
  hang      sleep until killed
  hang_child  start a child that sleeps, write both process ids to a file of
            its own in the folder $STAND_IN_PIDS, then sleep until killed
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

log = os.environ.get("STAND_IN_LOG")
prompt = sys.stdin.read()
if log:
    with open(log, "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": prompt}, f)

mode = os.environ.get("STAND_IN_MODE", "ok")
content = json.loads(os.environ.get("STAND_IN_OUTPUT", '{"verdict": "accept"}'))
#: the documented result has no top-level model; it keys `modelUsage`
model_usage = json.loads(
    os.environ.get("STAND_IN_MODEL_USAGE", "")
    or json.dumps(
        {
            "claude-sonnet-4-6": {
                "inputTokens": 100,
                "outputTokens": 40,
                "cacheReadInputTokens": 5,
                "cacheCreationInputTokens": 20,
                "webSearchRequests": 0,
                "costUSD": 0.0123,
                "contextWindow": 200000,
                "maxOutputTokens": 32000,
            }
        }
    )
)
if mode == "ok":
    print(
        json.dumps(
            {
                "type": "result",
                "is_error": False,
                "result": "done",
                "structured_output": content,
                "total_cost_usd": 0.0123,
                "usage": {
                    "input_tokens": 100,
                    "cache_creation_input_tokens": 20,
                    "cache_read_input_tokens": 5,
                    "output_tokens": 40,
                },
                "modelUsage": model_usage,
            }
        )
    )
elif mode == "bare":
    print(json.dumps({"type": "result", "result": json.dumps(content)}))
elif mode == "error":
    print(
        json.dumps(
            {
                "type": "result",
                "is_error": True,
                "result": "budget reached",
                "total_cost_usd": 0.5,
                "usage": {"input_tokens": 900, "output_tokens": 10},
                "modelUsage": model_usage,
            }
        )
    )
elif mode == "exit_result":
    print(
        json.dumps({"type": "result", "is_error": True, "usage": {"output_tokens": 7}})
    )
    sys.exit(3)
elif mode == "exit":
    print("something went wrong", file=sys.stderr)
    sys.exit(3)
elif mode == "garbage":
    print("I think the answer is yes")
elif mode == "hang":
    time.sleep(120)
elif mode == "hang_child":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    # one file per agent: two processes appending to one file can lose a line
    folder = os.environ["STAND_IN_PIDS"]
    part = os.path.join(folder, f"{os.getpid()}.part")
    with open(part, "w", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {child.pid}")
    os.replace(part, os.path.join(folder, f"{os.getpid()}.pids"))
    time.sleep(60)
