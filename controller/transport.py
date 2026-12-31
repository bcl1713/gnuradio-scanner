"""Bounded, fail-closed client for the receiver JSON-line protocol.

The receiver also supports legacy F/M/S/P commands; this adapter uses JSON.
"""
import json
import math
import socket
import time


class ReceiverAdapter:
    def __init__(self, host='127.0.0.1', port=17356, timeout=1, stale_timeout=1):
        if host != '127.0.0.1':
            raise ValueError('loopback required')
        self.address, self.timeout = (host, port), timeout
        self.audio_spectrum = None
        self.generation = None
        self.sequence = 0
        if stale_timeout <= 0: raise ValueError('stale timeout must be positive')
        self.stale_timeout = stale_timeout
        self.last_fresh = None

    def _request(self, request):
        with socket.create_connection(self.address, self.timeout) as sock:
            sock.settimeout(self.timeout)
            sock.sendall((json.dumps(request, allow_nan=False) + '\n').encode())
            with sock.makefile('rb') as stream:
                raw = stream.readline(65537)
        if not raw.endswith(b'\n') or len(raw) > 65536:
            raise RuntimeError('invalid receiver response')
        response = json.loads(raw)
        if not isinstance(response, dict) or response.get('ok') is not True:
            raise RuntimeError('receiver rejected command')
        return response

    def tune(self, channel, threshold):
        self.audio_spectrum = None
        self.generation = None
        response = self._request({'op': 'tune', 'frequency': channel['frequency'],
                                  'mode': channel['mode'], 'threshold': threshold})
        generation = response.get('generation')
        if type(generation) is not int or generation < 1:
            raise RuntimeError('invalid generation')
        self.generation, self.sequence = generation, 0
        self.last_fresh = time.monotonic()

    def power(self):
        if self.generation is None:
            raise RuntimeError('no confirmed generation')
        response = self._request({'op': 'power'})
        if response.get('generation') != self.generation:
            raise RuntimeError('wrong generation')
        sequence = response.get('sequence')
        if type(sequence) is not int or sequence < self.sequence:
            raise RuntimeError('invalid sample sequence')
        if sequence == self.sequence:
            if time.monotonic() - self.last_fresh >= self.stale_timeout:
                raise RuntimeError('no fresh sample')
            return None
        value = response.get('power_dbfs')
        if type(value) not in (int, float) or not math.isfinite(value):
            raise RuntimeError('invalid power')
        frame = response.get('audio_spectrum')
        self.audio_spectrum = None
        if (isinstance(frame, dict) and type(frame.get('at')) in (int, float)
                and type(frame.get('id')) is int and type(frame.get('silent')) is bool
                and isinstance(frame.get('bins'), list)
                and len(frame['bins']) == (0 if frame['silent'] else 133)
                and all(type(x) is int and -100 <= x <= 6 for x in frame['bins'])):
            self.audio_spectrum = {k:frame[k] for k in ('at','id','silent','bins')}
        self.sequence = sequence
        self.last_fresh = time.monotonic()
        return value