import _boot  # noqa: F401  # pyright: ignore[reportUnusedImport]
import rt_common

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()
req = rt_common.read_request(req_path)
rt_common.write_result(out_path, {"x": req["x"]})
