import os

import _boot  # noqa: F401  # pyright: ignore[reportUnusedImport]
import rt_common

print("noise before protect_stdout")
req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()
print("noise after protect_stdout")
os.write(1, b"raw fd-1 noise\n")
rt_common.write_result(out_path, {"ok": True})
