import asyncio
import os
import signal


class EnrichmentError(RuntimeError):
    pass


def positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


async def run_process(command: list[str], timeout: int, operation: str) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise EnrichmentError(f"{operation}: could not start process") from error

    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError) as error:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.communicate()
        if isinstance(error, TimeoutError):
            raise EnrichmentError(f"{operation}: timed out after {timeout} seconds") from error
        raise

    if process.returncode:
        detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
        reason = detail[-1][:750] if detail else f"exit code {process.returncode}"
        raise EnrichmentError(f"{operation}: {reason}")
    return stdout.decode("utf-8").strip()
