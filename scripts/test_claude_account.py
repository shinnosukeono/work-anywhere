import email.message
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import unittest
import urllib.error
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import claude_account
from claude_account import (ClaudeAccount, CodexAccount, GeminiAccount, normalize_gemini_usage,
                            normalize_models, normalize_usage, parse_gemini_models)

LAST_GOOD = {'0': {'limitName': 'Claude', 'primary': {'usedPercent': 40, 'windowDurationMins': 300, 'resetsAt': None}}}


class AccountRefreshFailureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def fake_codex(self, body):
        path = Path(self.tmp.name) / 'codex'
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)
        return str(path)

    def test_claude_usage_with_unexpected_payload_keeps_last_result_and_marks_stale(self):
        account = ClaudeAccount('claude', self.tmp.name)
        account.models_at = time.time()  # skip the model probe
        account.usage = {'rateLimitsByLimitId': LAST_GOOD, 'checkedAt': 1, 'stale': False}
        credentials = json.dumps({'claudeAiOauth': {'accessToken': 'token'}})
        with patch.object(claude_account.Path, 'read_text', return_value=credentials), \
             patch.object(claude_account.urllib.request, 'urlopen', return_value=io.BytesIO(b'[]')):
            account.refresh()
        self.assertTrue(account.usage['stale'])
        self.assertEqual(account.usage['rateLimitsByLimitId'], LAST_GOOD)

    def test_malformed_model_list_does_not_skip_the_usage_refresh(self):
        account = ClaudeAccount('claude', self.tmp.name)
        probe = json.dumps({'type': 'control_response', 'response': {'response': {
            'models': [{'value': 'opus', 'resolvedModel': 'claude-opus-5-5'}]}}})  # no displayName
        done = subprocess.CompletedProcess(['claude'], 0, stdout=probe + '\n', stderr='')
        credentials = json.dumps({'claudeAiOauth': {'accessToken': 'token'}})
        usage = json.dumps({'five_hour': {'utilization': 7, 'resets_at': None}}).encode()
        with patch.object(claude_account.subprocess, 'run', return_value=done), \
             patch.object(claude_account.Path, 'read_text', return_value=credentials), \
             patch.object(claude_account.urllib.request, 'urlopen', return_value=io.BytesIO(usage)):
            account.refresh()
        self.assertFalse(account.usage['stale'])
        self.assertEqual(account.usage['rateLimitsByLimitId']['0']['primary']['usedPercent'], 7)

    def test_gemini_usage_with_unexpected_payload_marks_stale(self):
        account = GeminiAccount('agy', self.tmp.name)
        done = subprocess.CompletedProcess(['agy', 'usage', '--json'], 0, stdout='[]', stderr='')
        with patch.object(claude_account.subprocess, 'run', return_value=done):
            account.refresh()
        self.assertTrue(account.usage['stale'])

    def test_codex_usage_with_unexpected_message_marks_stale(self):
        account = CodexAccount(lambda: self.fake_codex("echo '[1]'"))
        account.refresh()
        self.assertTrue(account.usage['stale'])

    def test_codex_usage_gives_up_on_a_silent_app_server(self):
        pid_file = Path(self.tmp.name) / 'pid'
        account = CodexAccount(lambda: self.fake_codex(f'echo $$ > {pid_file}\nexec sleep 30'), timeout=1)
        started = time.monotonic()
        account.refresh()
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(account.usage['stale'])
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)


class GeminiUsageFailureTests(unittest.TestCase):
    """A failed agy usage read keeps agy's reason, and a sign-in problem is told apart from the rest."""

    SIGNED_OUT = 'Error: Please sign in to view account usage. Launch the CLI without arguments to sign in.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.account = GeminiAccount('agy', self.tmp.name)
        self.account.models_at = time.time()  # the model list is another test's subject

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, returncode=0, stdout='', stderr='', error=None):
        self.account.usage_at = 0  # due now
        done = subprocess.CompletedProcess(['agy', 'usage', '--json'], returncode, stdout=stdout, stderr=stderr)
        run = patch.object(claude_account.subprocess, 'run', side_effect=error) if error else \
            patch.object(claude_account.subprocess, 'run', return_value=done)
        with run:
            self.account.refresh()
        return self.account.usage

    def test_signed_out_read_says_so_and_keeps_agy_reason(self):
        usage = self.read(1, stderr=self.SIGNED_OUT + '\n')
        self.assertEqual((usage['stale'], usage['signedOut']), (True, True))
        self.assertEqual(usage['error'], 'Gemini 未登录，请在「账号与订阅」中登录 Antigravity')
        self.assertEqual(usage['reason'], self.SIGNED_OUT)

    def test_other_failures_show_agy_first_stderr_line(self):
        usage = self.read(1, stderr='\n  Error: backend unavailable (503)\nretry later\n')
        self.assertEqual((usage['stale'], usage['signedOut']), (True, False))
        self.assertEqual(usage['reason'], 'Error: backend unavailable (503)')
        self.assertEqual(usage['error'], 'Gemini 额度刷新失败：backend unavailable (503)')

    def test_failed_status_in_json_and_timeouts_have_a_reason_too(self):
        usage = self.read(0, stdout=json.dumps({'status': 'ERROR', 'error': 'quota service down'}))
        self.assertEqual(usage['error'], 'Gemini 额度刷新失败：quota service down')
        usage = self.read(error=subprocess.TimeoutExpired(['agy'], 20))
        self.assertEqual(usage['error'], 'Gemini 额度刷新失败：agy usage 超时')
        self.assertFalse(usage['signedOut'])

    def test_failure_keeps_last_numbers_and_success_clears_the_error(self):
        good = {'status': 'SUCCESS', 'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
            {'window': '5h', 'remaining_fraction': 0.75, 'reset_time': '2026-12-04T15:36:59Z'}]}]}}}
        numbers = self.read(0, stdout=json.dumps(good))['rateLimitsByLimitId']
        usage = self.read(1, stderr=self.SIGNED_OUT)
        self.assertEqual(usage['rateLimitsByLimitId'], numbers)
        usage = self.read(0, stdout=json.dumps(good))
        self.assertEqual((usage['stale'], usage.get('signedOut', False), usage.get('error'), usage.get('reason')), (False, False, None, None))


AGY_MODELS = """gemini-4-neon-high\tGemini 4 Neon (High)
gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)
gemini-pro-orchestrator\tOrchestrator (Carbon)
claude-opus-5-5-high\tClaude Opus 5.5 (High)
claude-sonnet-5-5-low\tClaude Sonnet 5.5 (Low)
"""


class GeminiModelTests(unittest.TestCase):
    """The Gemini menu is what agy models lists, Claude models included, in its order; agy's log names the default."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = FakeClock(1_000_000.0)
        self.calls, self.listing, self.log = [], AGY_MODELS, 'I1207 model_config_manager.go:375] Propagating selected model override to backend: label="Gemini 4 Neon (High)"\n'
        for patcher in (patch.object(claude_account, 'time', self.clock), patch.object(claude_account.subprocess, 'run', side_effect=self.fake_agy)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def fake_agy(self, command, **kwargs):
        if command[-2:] == ['usage', '--json']:
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({'status': 'SUCCESS', 'command': {'data': {'groups': []}}}), stderr='')
        self.calls.append(command[1:])
        if self.listing is None:
            return subprocess.CompletedProcess(command, 1, stdout='', stderr='Error: backend unavailable')
        if '--log-file' in command:
            Path(command[command.index('--log-file') + 1]).write_text(self.log)
        return subprocess.CompletedProcess(command, 0, stdout=self.listing, stderr='Fetching available models...\n')

    def test_parse_keeps_agy_order_ids_and_names(self):
        self.assertEqual(parse_gemini_models('Fetching available models...\n' + AGY_MODELS + 'default\tDefault\n\n'), [
            {'id': 'gemini-4-neon-high', 'name': 'Gemini 4 Neon (High)', 'provider': 'gemini'},
            {'id': 'gemini-4-neon-xhigh', 'name': 'Gemini 4 Neon (XHigh)', 'provider': 'gemini'},
            {'id': 'gemini-pro-orchestrator', 'name': 'Orchestrator (Carbon)', 'provider': 'gemini'},
            {'id': 'claude-opus-5-5-high', 'name': 'Claude Opus 5.5 (High)', 'provider': 'gemini'},
            {'id': 'claude-sonnet-5-5-low', 'name': 'Claude Sonnet 5.5 (Low)', 'provider': 'gemini'}])

    def test_models_are_read_hourly_with_the_default_from_agy_log(self):
        account = GeminiAccount('agy', self.tmp.name)
        self.assertEqual((account.models, account.default_model), ([], None))
        account.refresh()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual((self.calls[0][0], self.calls[0][2]), ('--log-file', 'models'))
        self.assertFalse(Path(self.calls[0][1]).exists(), "agy's log for the read is not left behind")
        self.assertEqual([m['id'] for m in account.models][-2:], ['claude-opus-5-5-high', 'claude-sonnet-5-5-low'])
        self.assertEqual(account.default_model, 'Gemini 4 Neon (High)')
        for offset in (300, 1800, 3599):
            self.clock.now = 1_000_000.0 + offset
            account.refresh()
        self.assertEqual(len(self.calls), 1, 'at most once an hour')
        self.clock.now = 1_000_000.0 + 3600
        self.log = 'nothing about the model\n'
        account.refresh()
        self.assertEqual((len(self.calls), account.default_model), (2, None), 'no label in the log: plain default')
        self.clock.now += 3600
        self.log = 'label="Not A Listed Model"\nPropagating selected model override to backend: label="Something Else"\n'
        account.refresh()
        self.assertIsNone(account.default_model, 'a label agy does not list is not trusted')

    def test_failed_read_keeps_the_last_list_and_retries_in_five_minutes(self):
        account = GeminiAccount('agy', self.tmp.name)
        account.refresh()
        listed = account.models
        self.listing = None
        self.clock.now += 3600
        account.refresh()
        self.assertEqual((account.models, account.default_model), (listed, 'Gemini 4 Neon (High)'))
        self.clock.now += 299
        account.refresh()
        self.assertEqual(len(self.calls), 2)
        self.clock.now += 1
        self.listing = ''  # nothing listed counts as a failure too
        account.refresh()
        self.assertEqual((len(self.calls), account.models), (3, listed))

    def test_no_model_read_while_signed_out(self):
        account = GeminiAccount('agy', self.tmp.name)
        account.usage = {'rateLimitsByLimitId': {}, 'signedOut': True}
        account.usage_at = self.clock.now  # usage is not due
        account.refresh()
        self.assertEqual(self.calls, [], 'agy models cannot list anything while signed out')
        self.clock.now += 300
        account.usage_at = self.clock.now
        account.usage = {'rateLimitsByLimitId': {}, 'stale': False}
        account.refresh()
        self.assertEqual(len(self.calls), 1, 'tried again five minutes later')


class FakeClock:
    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now


class HourlyRefreshTests(unittest.TestCase):
    """Claude and Codex quota changes slowly: read at most once an hour, and the Claude model list too."""

    def test_quota_and_the_claude_model_list_are_read_at_most_once_an_hour(self):
        self.assertEqual(claude_account.USAGE_INTERVAL, 3600)
        clock, calls = FakeClock(1_000_000.0), []
        def popen(command, **kwargs):
            calls.append(Path(command[0]).name)
            raise OSError('not started')
        def run(command, **kwargs):
            calls.append(Path(command[0]).name)
            return subprocess.CompletedProcess(command, 0, stdout='[]', stderr='')
        def urlopen(request, timeout):
            calls.append('usage-api')
            raise OSError('offline')
        with tempfile.TemporaryDirectory() as home, patch.object(claude_account, 'time', clock), \
                patch.object(claude_account.Path, 'home', return_value=Path(home)), \
                patch.object(claude_account.subprocess, 'Popen', side_effect=popen), \
                patch.object(claude_account.subprocess, 'run', side_effect=run), \
                patch.object(claude_account.urllib.request, 'urlopen', side_effect=urlopen):
            (Path(home) / '.claude').mkdir()
            (Path(home) / '.claude/.credentials.json').write_text(json.dumps({'claudeAiOauth': {'accessToken': 't'}}))
            claude = ClaudeAccount('claude', home)
            claude.models_at = clock.now  # the model list was just read
            accounts = [claude, CodexAccount(lambda: 'codex')]
            for offset in (0, 60, 1800, 3599):
                clock.now = 1_000_000.0 + offset
                for account in accounts:
                    account.refresh()
            self.assertEqual(sorted(calls), ['codex', 'usage-api'], 'one read each in the first hour, failures included')
            clock.now = 1_000_000.0 + 3600
            for account in accounts:
                account.refresh()
            self.assertEqual(sorted(calls), ['claude', 'codex', 'codex', 'usage-api', 'usage-api'])

    def test_gemini_quota_read_leaves_no_agy_log_behind(self):
        # Without --log-file every agy run adds a log under ~/.gemini; a read every five minutes would pile them up.
        seen = []
        def run(command, **kwargs):
            seen.append(command)
            Path(command[command.index('--log-file') + 1]).write_text('agy log')
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({'status': 'SUCCESS', 'command': {'data': {'groups': []}}}), stderr='')
        with patch.object(claude_account.subprocess, 'run', side_effect=run):
            account = GeminiAccount('agy', '/tmp')
            account._read_usage()
        self.assertEqual(seen[0][-2:], ['usage', '--json'])
        self.assertFalse(Path(seen[0][seen[0].index('--log-file') + 1]).exists())
        self.assertFalse(account.usage['stale'])

    def test_gemini_quota_is_read_every_five_minutes_and_right_after_a_task(self):
        clock, reads, fail = FakeClock(1_000_000.0), [], [False]
        good = json.dumps({'status': 'SUCCESS', 'command': {'data': {'groups': []}}})
        def run(command, **kwargs):
            if command[-2:] == ['usage', '--json']:
                reads.append(clock.now - 1_000_000.0)
                return subprocess.CompletedProcess(command, 1 if fail[0] else 0, stdout='' if fail[0] else good, stderr='Error: offline')
            raise OSError('not part of this test')
        with patch.object(claude_account, 'time', clock), patch.object(claude_account.subprocess, 'run', side_effect=run):
            account = GeminiAccount('agy', '/tmp')
            for offset in (0, 60, 299, 300, 450, 600):
                clock.now = 1_000_000.0 + offset
                account.refresh()
            self.assertEqual(reads, [0, 300, 600], 'every five minutes')
            account.refresh_soon()  # a Gemini task just finished
            clock.now = 1_000_000.0 + 610
            account.refresh()
            self.assertEqual(reads[-1], 610, 'read again right after a task')
            fail[0] = True
            clock.now = 1_000_000.0 + 910
            account.refresh()
            self.assertTrue(account.usage['stale'])
            fail[0] = False
            for offset in (1000, 1209, 1210):
                clock.now = 1_000_000.0 + offset
                account.refresh()
            self.assertEqual(reads, [0, 300, 600, 610, 910, 1210], 'a failed read is retried five minutes later')
            self.assertFalse(account.usage['stale'])


class ClaudeRateLimitTests(unittest.TestCase):
    """The usage endpoint is shared with Claude Code itself; back off when it throttles."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name) / 'home'
        (home / '.claude').mkdir(parents=True)
        (home / '.claude/.credentials.json').write_text(json.dumps({'claudeAiOauth': {'accessToken': 'token'}}))
        self.state_file = Path(self.tmp.name) / 'claude-usage.json'
        self.clock = FakeClock(1_000_000.0)
        self.responses = []
        self.requests = []
        def urlopen(request, timeout):
            self.requests.append(self.clock.now)
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return io.BytesIO(json.dumps(response).encode())
        # These tests check the backoff and restart mechanics at a one-minute cadence; the real cadence is hourly.
        self.patches = [patch.object(claude_account, 'USAGE_INTERVAL', 60), patch.object(claude_account, 'time', self.clock),
                        patch.object(claude_account.Path, 'home', return_value=home),
                        patch.object(claude_account.urllib.request, 'urlopen', side_effect=urlopen)]
        for item in self.patches:
            item.start()
        self.restart()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def restart(self):
        """A bridge restart: a new account object reading the same usage record."""
        self.account = ClaudeAccount('claude', '/tmp', state_file=self.state_file)
        self.account.models_at = float('inf')  # never run the model probe in these tests

    def shown_percent(self):
        return self.account.usage['rateLimitsByLimitId']['0']['primary']['usedPercent']

    def test_restart_shows_last_usage_and_keeps_the_cadence(self):
        self.responses = [{'five_hour': {'utilization': 9}}, {'five_hour': {'utilization': 11}}]
        self.refresh_at(0)
        self.clock.now = 1_000_020.0
        self.restart()
        self.assertEqual(self.shown_percent(), 9)  # visible before any new request
        self.refresh_at(20)
        self.refresh_at(59)
        self.assertEqual(len(self.requests), 1)
        self.refresh_at(60)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.shown_percent(), 11)

    def test_restart_continues_a_rate_limit_pause(self):
        self.responses = [{'five_hour': {'utilization': 9}}, self.throttled(), self.throttled(), {'five_hour': {'utilization': 12}}]
        self.refresh_at(-60)
        self.refresh_at(0)  # 429: pause 5 minutes
        self.restart()
        self.assertEqual(self.shown_percent(), 9)
        self.assertTrue(self.account.usage['stale'])
        self.refresh_at(30)
        self.refresh_at(299)
        self.refresh_at(300)  # 429 again: pause doubles to 10 minutes
        self.restart()
        self.refresh_at(899)
        self.refresh_at(900)
        self.assertEqual([t - 1_000_000.0 for t in self.requests], [-60, 0, 300, 900])
        self.assertEqual(self.shown_percent(), 12)

    def test_unreadable_usage_record_is_ignored(self):
        self.state_file.write_text('{not json')
        self.restart()
        self.responses = [{'five_hour': {'utilization': 9}}]
        self.refresh_at(0)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.shown_percent(), 9)

    @staticmethod
    def throttled(retry_after='0'):
        headers = email.message.Message()
        headers['Retry-After'] = retry_after
        return urllib.error.HTTPError('https://api.anthropic.com/api/oauth/usage', 429, 'Too Many Requests', headers, None)

    def refresh_at(self, offset):
        self.clock.now = 1_000_000.0 + offset
        self.account.refresh()

    def test_rate_limit_pauses_usage_requests_for_five_minutes(self):
        self.responses = [self.throttled(), {'five_hour': {'utilization': 9}}]
        self.refresh_at(0)
        self.assertTrue(self.account.usage['stale'])
        for offset in (60, 120, 299):
            self.refresh_at(offset)
        self.assertEqual(self.requests, [1_000_000.0])
        self.refresh_at(300)
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.account.usage['stale'])

    def test_repeated_rate_limits_double_the_pause_up_to_thirty_minutes_and_success_resets_it(self):
        # Pauses: 300, 600, 1200, 1800 (cap), 1800; then a success, then 300 again.
        self.responses = [self.throttled()] * 5 + [{'five_hour': {'utilization': 9}}, self.throttled(), {'five_hour': {'utilization': 9}}]
        self.refresh_at(0)
        for offset in (300, 900, 2100, 3900, 5700):
            self.refresh_at(offset - 1)  # one second early: still paused
            self.refresh_at(offset)
        self.assertEqual([t - 1_000_000.0 for t in self.requests], [0, 300, 900, 2100, 3900, 5700])
        self.assertFalse(self.account.usage['stale'])
        self.refresh_at(5760)  # normal cadence after a success
        self.refresh_at(6059)
        self.refresh_at(6060)
        self.assertEqual([t - 1_000_000.0 for t in self.requests][-2:], [5760, 6060])

    def test_server_retry_after_longer_than_the_pause_is_honoured(self):
        self.responses = [self.throttled('1200'), {'five_hour': {'utilization': 9}}]
        self.refresh_at(0)
        self.refresh_at(300)
        self.refresh_at(1199)
        self.assertEqual(len(self.requests), 1)
        self.refresh_at(1200)
        self.assertEqual(len(self.requests), 2)

    def test_other_failures_keep_the_normal_retry(self):
        self.responses = [urllib.error.URLError('network down'), {'five_hour': {'utilization': 9}}]
        self.refresh_at(0)
        self.refresh_at(60)
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.account.usage['stale'])


class AccountTests(unittest.TestCase):
    def test_models_keep_real_selection_ids_and_version_names(self):
        models = normalize_models([
            {'value': 'default', 'resolvedModel': 'claude-opus-5-5', 'displayName': 'Default'},
            {'value': 'opus', 'resolvedModel': 'claude-opus-5-5', 'displayName': 'Opus 5.5'},
            {'value': 'claude-fable-5-2', 'resolvedModel': 'claude-fable-5-2', 'displayName': 'Fable 5.2'}])
        self.assertEqual(models[0]['name'], 'Default · Opus 5.5')
        self.assertEqual(models[1]['id'], 'opus')
        self.assertEqual(models[2]['name'], 'Fable 5.2')

    def test_usage_keeps_zero_and_model_scopes(self):
        data = normalize_usage({'limits': [
            {'kind': 'session', 'percent': 0, 'resets_at': '2026-12-04T11:50:00Z'},
            {'kind': 'weekly_all', 'percent': 24},
            {'kind': 'weekly_scoped', 'percent': 12, 'scope': {'model': {'display_name': 'Fable'}}}]})
        limits = list(data['rateLimitsByLimitId'].values())
        self.assertEqual(limits[0]['primary']['usedPercent'], 0)
        self.assertEqual(limits[0]['primary']['windowDurationMins'], 300)
        self.assertEqual(limits[2]['limitName'], 'Claude · Fable')
        self.assertEqual(limits[2]['primary']['windowDurationMins'], 10080)

    def test_a_window_with_no_use_yet_counts_as_zero(self):
        # Right after the 5-hour window resets, Claude reports it with no utilization: that is 0%, not a missing window.
        data = normalize_usage({'five_hour': {'utilization': None, 'resets_at': None},
                                'seven_day': {'utilization': 70, 'resets_at': '2026-12-09T04:00:00Z'}})
        windows = [limit['primary'] for limit in data['rateLimitsByLimitId'].values()]
        self.assertEqual([(w['windowDurationMins'], w['usedPercent']) for w in windows], [(300, 0), (10080, 70)])

    def test_usage_ignores_malformed_reset_timestamp(self):
        data = normalize_usage({'limits': [{'kind': 'session', 'percent': 15, 'resets_at': 'not-a-timestamp'}]})
        limits = list(data['rateLimitsByLimitId'].values())
        self.assertEqual(len(limits), 1)
        self.assertEqual(limits[0]['primary']['usedPercent'], 15)
        self.assertIsNone(limits[0]['primary']['resetsAt'])

    def test_gemini_usage_converts_remaining_fractions_and_skips_unused_groups(self):
        payload = {
            'status': 'SUCCESS',
            'command': {
                'name': 'usage',
                'data': {
                    'groups': [
                        {
                            'name': 'Gemini Models',
                            'buckets': [
                                {'id': 'gemini-weekly', 'window': 'weekly', 'remaining_fraction': 0.5616, 'reset_time': '2026-12-10T08:49:08Z'},
                                {'id': 'gemini-5h', 'window': '5h', 'remaining_fraction': 0.8744, 'reset_time': '2026-12-04T15:36:59Z'},
                            ],
                        },
                        {
                            'name': 'Claude and GPT models',
                            'buckets': [
                                {'id': '3p-weekly', 'window': 'weekly', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'},
                                {'id': '3p-5h', 'window': '5h', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'},
                            ],
                        },
                    ],
                },
            },
        }
        data = normalize_gemini_usage(payload)
        limits = list(data['rateLimitsByLimitId'].values())
        self.assertNotIn('extra', limits[0])
        self.assertEqual(len(limits), 1)
        self.assertEqual(limits[0]['limitName'], 'Gemini')
        self.assertEqual(limits[0]['primary']['usedPercent'], 13)
        self.assertEqual(limits[0]['primary']['windowDurationMins'], 300)
        self.assertIsNotNone(limits[0]['primary']['resetsAt'])
        self.assertEqual(limits[0]['secondary']['usedPercent'], 44)
        self.assertEqual(limits[0]['secondary']['windowDurationMins'], 10080)

    def test_gemini_usage_groups_are_told_apart_by_name_not_position(self):
        def bucket(window, remaining, reset):
            return {'window': window, 'remaining_fraction': remaining, 'reset_time': reset}
        third = {'name': 'Claude and GPT models', 'buckets': [bucket('weekly', 0.9, '2026-12-11T00:00:00Z'), bucket('5h', 0.6, '2026-12-06T20:00:00Z')]}
        gemini = {'name': 'Gemini Models', 'buckets': [bucket('5h', 0.8, '2026-12-06T18:00:00Z'), bucket('weekly', 0.7, '2026-12-12T00:00:00Z')]}
        payload = {'status': 'SUCCESS', 'command': {'data': {'groups': [third, gemini]}}}
        limits = normalize_gemini_usage(payload)['rateLimitsByLimitId']
        self.assertEqual(list(limits), ['gemini-models', 'claude-and-gpt-models'], "Gemini's own group comes first whatever agy's order")
        self.assertEqual({k: v for k, v in limits['gemini-models'].items() if k not in ('primary', 'secondary')},
                         {'limitName': 'Gemini', 'group': 'Gemini Models'})
        self.assertEqual((limits['gemini-models']['primary']['usedPercent'], limits['gemini-models']['secondary']['usedPercent']), (20, 30))
        other = limits['claude-and-gpt-models']
        self.assertEqual((other['limitName'], other['group'], other['extra']), ('Claude/GPT', 'Claude and GPT models', True))
        self.assertEqual([(w['windowDurationMins'], w['usedPercent']) for w in (other['primary'], other['secondary'])], [(300, 40), (10080, 10)])
        # Unused, agy reports the 1970 placeholder as the reset time: the group is left out.
        third['buckets'] = [bucket('weekly', 0.9, '1970-01-01T00:00:00Z'), bucket('5h', 0.6, '1970-01-01T00:00:00Z')]
        self.assertEqual(list(normalize_gemini_usage(payload)['rateLimitsByLimitId']), ['gemini-models'])

    def test_gemini_subprocess_env_disables_dbus_only_when_file_token_exists(self):
        import tempfile
        from claude_account import gemini_subprocess_env
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with patch('claude_account.sys.platform', 'linux'):
                self.assertIsNone(gemini_subprocess_env(home))
                token = home / '.gemini' / 'antigravity-cli' / 'antigravity-oauth-token'
                token.parent.mkdir(parents=True)
                token.write_text('{}')
                env = gemini_subprocess_env(home)
                self.assertEqual(env['DBUS_SESSION_BUS_ADDRESS'], 'disabled:')
                token.rename(token.with_name('antigravity-oauth-token-unified'))
                self.assertEqual(gemini_subprocess_env(home)['DBUS_SESSION_BUS_ADDRESS'], 'disabled:')
            with patch('claude_account.sys.platform', 'darwin'):
                self.assertIsNone(gemini_subprocess_env(home))

    def test_terminal_login_change_refreshes_cached_signout_without_five_minute_wait(self):
        with tempfile.TemporaryDirectory() as folder:
            account = GeminiAccount('agy', folder, home=folder)
            account.usage = {'signedOut': True, 'stale': True}
            account.usage_at = account.models_at = time.time()
            def refreshed():
                account.usage = {'stale': False, 'rateLimitsByLimitId': {}}
            with patch.object(account, '_read_usage', side_effect=refreshed) as usage, \
                 patch.object(account, '_read_models') as models:
                account.refresh()
                usage.assert_not_called()
                token = Path(folder) / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
                token.parent.mkdir(parents=True)
                token.write_text('fixture login metadata changed')
                account.refresh()
                self.assertFalse(account.usage['stale'])
                self.assertNotIn('signedOut', account.usage)
                self.assertEqual(usage.call_count, 1)
                self.assertEqual(models.call_count, 1)
                account.refresh()
                self.assertEqual(usage.call_count, 1, 'unchanged login retains normal polling interval')
                token.unlink()
                account.refresh()
                self.assertEqual(usage.call_count, 2, 'logout also invalidates the cached quota')

    def test_unified_file_login_uses_headless_loader_without_changing_parent_environment(self):
        with tempfile.TemporaryDirectory() as folder, patch('claude_account.sys.platform', 'linux'), \
             patch.dict(os.environ, {'SSH_CONNECTION': '', 'SSH_CLIENT': '', 'DISPLAY': '', 'WAYLAND_DISPLAY': ''}):
            store = Path(folder) / '.gemini/antigravity-cli'
            store.mkdir(parents=True)
            (store / 'antigravity-oauth-token').write_text('{}')
            self.assertFalse(claude_account.gemini_subprocess_env(folder).get('SSH_CONNECTION'))
            (store / 'antigravity-oauth-token-unified').write_text('{}')
            env = claude_account.gemini_subprocess_env(folder)
            self.assertEqual(env['SSH_CONNECTION'], '127.0.0.1 0 127.0.0.1 0')
            self.assertEqual(os.environ['SSH_CONNECTION'], '')
            for key in ('SSH_CONNECTION', 'SSH_CLIENT', 'DISPLAY', 'WAYLAND_DISPLAY'):
                with self.subTest(key=key), patch.dict(os.environ, {key: 'existing'}):
                    env = claude_account.gemini_subprocess_env(folder)
                    self.assertEqual(env[key], 'existing')
                    if key != 'SSH_CONNECTION':
                        self.assertFalse(env.get('SSH_CONNECTION'))

    def test_login_changed_during_quota_read_is_checked_on_the_next_round(self):
        with tempfile.TemporaryDirectory() as folder:
            token = Path(folder) / '.gemini/antigravity-cli/antigravity-oauth-token-unified'
            token.parent.mkdir(parents=True)
            token.write_text('first')
            account = GeminiAccount('agy', folder, home=folder)
            with patch.object(account, '_read_usage', side_effect=lambda: token.write_text('second')) as usage, \
                 patch.object(account, '_read_models'):
                account.refresh()
                account.refresh()
                self.assertEqual(usage.call_count, 2)


if __name__ == '__main__':
    unittest.main()
