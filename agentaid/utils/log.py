"""Process diagnostics with task-local identity and transactional file migration."""

import json
import logging
import math
import os
import re
import shutil
import stat
import sys
import tempfile
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import RLock

from .errors import AgentAidError, InvalidConfigError


class DiagnosticLog:
    def __init__(self):
        self._lock = RLock()
        self._context = ContextVar('diagnostics', default={})
        self._in_sink: ContextVar[bool] = ContextVar('delivering', default=False)
        self._sink = None
        self._logger = logging.getLogger('agentaid')
        self._logger.propagate = False
        self._logger.setLevel(logging.INFO)
        self._console = logging.StreamHandler(sys.stderr)
        try:
            fd, name = tempfile.mkstemp(dir='/tmp', prefix='agentaid-', suffix='.jsonl')
            self._path = Path(name)
            self._file = RotatingFileHandler(name, delay=True, encoding='utf-8')
            self._file.stream = os.fdopen(fd, 'a', encoding='utf-8')
            os.fchmod(fd, 0o600)
        except OSError:
            print('AgentAid: cannot initialize diagnostics in /tmp', file=sys.stderr)
            raise

    def configure(self, directory, *, level='INFO', max_bytes=10485760, backup_count=3, sink=None):
        failure = None
        with self._lock:
            try:
                field = 'level'
                if type(level) is str:
                    level = {'DEBUG': 10, 'INFO': 20, 'WARN': 30, 'WARNING': 30,
                             'ERROR': 40}[level.upper()]
                if type(level) is not int or level not in (10, 20, 30, 40):
                    raise ValueError('level')
                for field, value in (('max_bytes', max_bytes), ('backup_count', backup_count)):
                    if type(value) is not int or value < 0:
                        raise ValueError(field)
                field = 'sink'
                if sink is not None and not callable(sink):
                    raise TypeError('sink')
                field = 'directory'
                self._moveFile(Path(directory).absolute() / 'agentaid.jsonl', max_bytes, backup_count)
                self._logger.setLevel(level)
                self._sink = sink
            except Exception as cause:
                failure = InvalidConfigError(details={'field': field})
                failure.__cause__ = cause
                print(f'AgentAid: retaining log at {self._path!r}', file=sys.stderr)
        if failure is not None:
            raise self.error(failure, action='log.configure')

    def _moveFile(self, target: Path, max_bytes: int, backup_count: int):
        for directory in reversed(target.parents):
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink():
                raise ValueError('linked log directory')
        old = self._file
        old.flush()
        source = os.fstat(old.stream.fileno())
        if not os.path.samestat(source, self._path.lstat()):
            raise ValueError('active log replaced')
        if target.exists() and os.path.samestat(source, target.lstat()):
            old.maxBytes, old.backupCount = max_bytes, backup_count
            return

        new = RotatingFileHandler(target, maxBytes=max_bytes, backupCount=backup_count,
                                  encoding='utf-8', delay=True)
        fd, staging = tempfile.mkstemp(dir=target.parent, prefix='.agentaid-')
        try:
            with os.fdopen(fd, 'wb', closefd=False) as output:
                os.fchmod(fd, 0o600)
                for path in (target, self._path):
                    try:
                        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    except FileNotFoundError:
                        if path == target:
                            continue
                        raise
                    with os.fdopen(descriptor, 'rb') as records:
                        metadata = os.fstat(descriptor)
                        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                            raise ValueError('unsafe log file')
                        if path == self._path and not os.path.samestat(source, metadata):
                            raise ValueError('source changed')
                        shutil.copyfileobj(records, output)
                        if metadata.st_size and os.pread(descriptor, 1, metadata.st_size - 1) != b'\n':
                            output.write(b'\n')
                output.flush()
                os.fsync(fd)
            new.stream = os.fdopen(fd, 'a', encoding='utf-8')
            os.replace(staging, target)
        except Exception:
            if new.stream is None:
                os.close(fd)
            else:
                new.close()
            Path(staging).unlink(missing_ok=True)
            raise

        previous = self._path
        self._file, self._path = new, target
        try:
            old.close()
            if os.path.samestat(source, previous.lstat()):
                previous.unlink()
        except OSError:
            self._console.handle(self._logger.makeRecord(
                'agentaid', logging.WARNING, '', 0, 'WARN log.cleanup Warning', (), None))

    @contextmanager
    def scope(self, *, domain_id=None, component=None, event_id=None):
        current = self._context.get().copy()
        if domain_id is not None and domain_id != current.get('domain_id'):
            current.pop('event_id', None)
        for key, value in (('domain_id', domain_id), ('component', component), ('event_id', event_id)):
            if value is not None:
                current[key] = value
        token = self._context.set(current)
        try:
            yield
        finally:
            self._context.reset(token)

    def debug(self, action, *, details=None):
        self._emit('DEBUG', action, details=details)

    def info(self, action, *, details=None):
        self._emit('INFO', action, details=details)

    def warn(self, err, *, action='runtime.degraded'):
        if not isinstance(err, (AgentAidError, Warning)):
            raise TypeError('expected AgentAidError or Warning')
        self._emit('WARN', action, err)

    def error(self, err, *, action='runtime.failed'):
        if not isinstance(err, Exception):
            raise TypeError('expected Exception')
        self._emit('ERROR', action, err)
        return err

    def _record(self, level, action, err=None, details=None):
        if type(action) is not str or not re.fullmatch(r'[\w-]+(?:\.[\w-]+)*', action) or len(action) > 128:
            raise ValueError('expected diagnostic action')
        structured = isinstance(err, AgentAidError)
        if structured:
            details = err.details
        safe = {}
        if type(details) is dict:
            for key in ('field', 'port', 'attempt', 'duration_ms', 'count', 'elapsed_ms',
                        'timeout_ms', 'size_bytes', 'status', 'errno', 'max_bytes', 'backup_count'):
                value = details.get(key)
                if key == 'field':
                    if type(value) is str and re.fullmatch(r'[a-zA-Z_][\w.\[\]-]{0,63}', value):
                        safe[key] = value
                elif type(value) in (int, float) and abs(value) <= 2**63 and math.isfinite(value):
                    safe[key] = value
        context = {}
        for key in ('domain_id', 'component', 'event_id'):
            value = self._context.get().get(key)
            context[key] = value if type(value) is str and re.fullmatch(r'[\w.:@/-]{1,128}', value) else None

        causes = []
        cause = err.__cause__ if err is not None else None
        while cause is not None and len(causes) < 6:
            causes.append(type(cause).__name__[:80])
            cause = cause.__cause__
        frames = []
        if level == 'ERROR' and not structured:
            tb = err.__traceback__
            while tb is not None:
                code = tb.tb_frame.f_code
                frames.append(f'{Path(code.co_filename).name[:80]}:{tb.tb_lineno}:{code.co_name[:80]}')
                frames = frames[-8:]
                tb = tb.tb_next
        return {
            'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
            'level': level, 'action': action, **context,
            'error_type': type(err).__name__[:80] if err is not None else None,
            'code': type(err).code if structured else None,
            'retryable': err.retryable if structured else None,
            'cause': causes or None, 'traceback': frames or None, 'details': safe,
        }

    def _emit(self, level, action, err=None, details=None):
        with self._lock:
            if isinstance(err, AgentAidError) and err._logged:
                return
            severity = logging.WARNING if level == 'WARN' else getattr(logging, level)
            if not self._logger.isEnabledFor(severity):
                return
            record = self._record(level, action, err, details)
            line = json.dumps(record, ensure_ascii=False, allow_nan=False)
            entry = self._logger.makeRecord('agentaid', severity, '', 0, line, (), None)
            handler = self._file
            size = handler.stream.tell()
            if (handler.maxBytes and handler.backupCount and size
                    and size + len(line.encode()) + 1 > handler.maxBytes):
                # Keep the old descriptor live until the new name is committed.
                old = handler.stream
                pending = None
                try:
                    pending = tempfile.NamedTemporaryFile(
                        mode='a', encoding='utf-8', dir=self._path.parent,
                        prefix='.agentaid-', delete=False)
                    os.fchmod(pending.fileno(), 0o600)
                    if not os.path.samestat(os.fstat(old.fileno()), self._path.lstat()):
                        raise OSError('active log replaced')
                    handler.stream = None  # delay=True prevents an insecure reopen.
                    handler.doRollover()
                    try:
                        os.replace(pending.name, self._path)
                    except OSError:
                        os.replace(f'{self._path}.1', self._path)
                        raise
                except OSError:
                    handler.stream = old
                    if pending is not None:
                        pending.close()
                        with suppress(OSError):
                            Path(pending.name).unlink(missing_ok=True)
                else:
                    handler.stream = pending
                    old.close()
            handler.stream.write(line + '\n')
            handler.flush()
            if isinstance(err, AgentAidError):
                err._logged = True
            label = f'{level:<5}'
            if self._console.stream.isatty() and 'NO_COLOR' not in os.environ:
                color = {'DEBUG': 36, 'INFO': 32, 'WARN': 33, 'ERROR': 31}[level]
                label = f'\033[{color}m{label}\033[0m'
            fields = ' '.join(record[k] for k in ('domain_id', 'component', 'event_id', 'error_type', 'code') if record[k])
            entry.msg = f"{record['timestamp']} {label} {action} {fields}".rstrip()
            self._console.handle(entry)
        self._deliver(record)

    def _deliver(self, record):
        sink = self._sink
        if sink is None or self._in_sink.get():
            return
        token = self._in_sink.set(True)
        try:
            sink(deepcopy(record))
        except Exception:
            self.warn(Warning(), action='log.sink_failed')
        finally:
            self._in_sink.reset(token)


Log = DiagnosticLog()
