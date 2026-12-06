import docker
import json
import tempfile
import threading
import time
from pathlib import Path
import shutil
import requests

_STATS_HOOK = (
    "import atexit, json, resource\nfrom pathlib import Path\n"
    "atexit.register(lambda: Path('/out/_stats.json').write_text("
    "json.dumps({'peak_ram_mb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)})))\n"
)


class SandBox:
    """sandbox env for running code"""
    def __init__(self, image: str = "sandbox:latest", mem_limit: str = "512m", pids_limit: int = 50, tmpfs_size: str = "64m"):

        self.image = image
        self.mem_limit = mem_limit
        self.pids_limit = pids_limit
        self.tmpfs_size = tmpfs_size
        try:
            self.client = docker.from_env()
            self.client.ping()
        except Exception:
            raise ConnectionError("Docker is not running. Please start Docker Desktop before running the pipeline.")
        self._lock = threading.Lock()
        self.image_size_mb = round(self.client.images.get(self.image).attrs.get("Size", 0) / 1_000_000, 1)
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.containers = 0
            self.total_time_s = 0.0
            self.max_peak_ram_mb = 0.0

    def summary(self) -> str:
        return (
            f"Docker Summary   | Image: {self.image_size_mb:.1f} MB | "
            f"Containers: {self.containers} | Total Time: {self.total_time_s:.2f}s | "
            f"Max Peak RAM: {self.max_peak_ram_mb:.1f} MB"
        )


    def run_code_in_sandbox(
        self,
        code: str,
        footer: str,
        csv_path: str = None,
        timeout: int = 30,
        collect_out_files: bool = False,
    ) -> dict:
        """
        Run Python code safely in a Docker container.

        Args:
            code: Python code to execute
            csv_path: Path to dataset CSV file to mount at /data/data.csv
            timeout: Maximum execution time in seconds
            collect_out_files: Mount a writable /out directory and return parsed *.json files

        Returns:
            dict with stdout, stderr, exit_code, and out_files
        """
        if not csv_path or not Path(csv_path).exists():
            raise FileNotFoundError(f"CSV dataset file not found: {csv_path}")

        tmp_dir = tempfile.mkdtemp()
        sandbox_dir = Path(tmp_dir) / "sandbox"
        sandbox_dir.mkdir()
        code_file = sandbox_dir / "script.py"

        with open(code_file, "w", encoding="utf-8") as f:
            f.write((_STATS_HOOK if collect_out_files else "") + code + "\n" + footer)

        volumes = {
            str(sandbox_dir): {"bind": "/sandbox", "mode": "ro"},
            str(Path(csv_path).resolve()): {"bind": "/data/data.csv", "mode": "ro"},
        }
        out_dir = None
        if collect_out_files:
            out_dir = Path(tmp_dir) / "out"
            out_dir.mkdir()
            volumes[str(out_dir)] = {"bind": "/out", "mode": "rw"}

        t0 = time.perf_counter()
        container = None
        try:
            container = self.client.containers.run(
                image=self.image,
                working_dir="/sandbox",
                volumes=volumes,
                command=["python", "/sandbox/script.py"],
                detach=True,
                mem_limit=self.mem_limit,
                memswap_limit=self.mem_limit,

                # security measure
                network_disabled=True,
                security_opt=["no-new-privileges"],
                cap_drop=["ALL"],
                read_only=True,
                pids_limit=self.pids_limit,
                tmpfs={"/tmp": f"size={self.tmpfs_size}"},
                environment={"MPLCONFIGDIR": "/tmp"},
            )

            # wait(timeout=...) only abandons our wait; it does NOT stop the
            # container. On expiry docker-py raises requests.exceptions.ReadTimeout,
            # so we catch it and kill the still-running container ourselves.
            result = container.wait(timeout=timeout)
            output = container.logs().decode("utf-8")
            exit_code = result["StatusCode"]

            res = {
                "stdout": output if exit_code == 0 else "",
                "stderr": "" if exit_code == 0 else output,
                "exit_code": exit_code,
            }

        except requests.exceptions.ReadTimeout:
            if container is not None:
                try:
                    container.kill()
                except Exception:
                    pass
            res = {
                "stdout": "",
                "stderr": f"Execution exceeded {timeout}s and was killed.",
                "exit_code": 124,
            }

        except Exception as e:
            res = {
                "stdout": "",
                "stderr": str(e),
                "exit_code": 1,
            }

        finally:
            if container:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
            out_files = {}
            if out_dir and out_dir.exists():
                for p in out_dir.glob("*.json"):
                    try:
                        out_files[p.name] = json.loads(p.read_text(encoding="utf-8"))
                    except Exception:
                        pass
            peak = float(out_files.pop("_stats.json", {}).get("peak_ram_mb") or 0.0)
            with self._lock:
                self.containers += 1
                self.total_time_s += time.perf_counter() - t0
                self.max_peak_ram_mb = max(self.max_peak_ram_mb, peak)
            res["out_files"] = out_files
            shutil.rmtree(tmp_dir, ignore_errors=True)

        return res

  