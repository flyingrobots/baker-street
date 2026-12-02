"""Run a trusted adapter with bounded pipes and a private POSIX process group."""

import json
import os
import selectors
import signal
import subprocess
import time

REQUEST_LIMIT = 256 * 1024
REPLY_LIMIT = 48 * 1024


class ExaminationError(ValueError):
    """The examination cannot establish a warranted result."""


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ExaminationError('The JSON document repeats a field.')
        result[key] = value
    return result


def decode(payload):
    def invalid_constant(_value):
        raise ExaminationError('The JSON document contains a non-finite number.')

    try:
        value = json.loads(payload, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
        # Valid JSON number syntax can still overflow Python's float. Escaped
        # lone surrogates likewise cannot enter the case's canonical UTF-8.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
        return value
    except (ValueError, RecursionError) as error:
        raise ExaminationError('The JSON document cannot enter the canonical UTF-8 record.') from error


def stop_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def exchange(process, payload, deadline):
    """Feed and read both pipes without buffering an unbounded response."""
    response = bytearray()
    pending = memoryview(payload)
    os.set_blocking(process.stdin.fileno(), False)
    os.set_blocking(process.stdout.fileno(), False)
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdin, selectors.EVENT_WRITE)
        selector.register(process.stdout, selectors.EVENT_READ)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ExaminationError('The adapter exceeded its time allowance.')
            for key, event in selector.select(remaining):
                fd = key.fd
                if event == selectors.EVENT_WRITE:
                    try:
                        pending = pending[os.write(fd, pending[:4096]):]
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        pending = pending[len(pending):]
                    if not pending:
                        selector.unregister(fd)
                        process.stdin.close()
                else:
                    try:
                        chunk = os.read(fd, min(8192, REPLY_LIMIT + 1 - len(response)))
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(fd)
                    response.extend(chunk)
                    if len(response) > REPLY_LIMIT:
                        raise ExaminationError('The adapter exceeded its reply allowance.')
    try:
        status = process.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired as error:
        raise ExaminationError('The adapter exceeded its time allowance.') from error
    if status:
        raise ExaminationError('The adapter declined or could not complete its commission.')
    return bytes(response)


def ask(command, request, timeout, environment):
    """Exchange one JSON document with a fresh adapter process."""
    payload = json.dumps(request, ensure_ascii=True, allow_nan=False).encode()
    if len(payload) > REQUEST_LIMIT:
        raise ExaminationError('The commission exceeded its request allowance.')
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True,
                              env=environment) as process:
            try:
                return decode(exchange(process, payload, time.monotonic() + timeout))
            finally:
                stop_group(process)
    except OSError as error:
        raise ExaminationError('The trusted adapter could not be started or read.') from error
