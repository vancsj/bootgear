"""Visible activity and lookup recognition without executing submitted text."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ledgerlib.nudge_activity import classify


@pytest.mark.parametrize("command,lookup,ledger,investigation", [
    pytest.param('gear memory-ledger ledger resolve q', True, True, False, id='lookup-gear-memory-ledger-ledger-resolve-q'),
    pytest.param('gear --host codex memory-ledger ledger show q', True, True, False, id='lookup-gear-host-codex-memory-ledger-ledger-show-q'),
    pytest.param('gear >out memory-ledger ledger resolve q', True, True, False, id='lookup-gear-out-memory-ledger-ledger-resolve-q'),
    pytest.param('a | grep x | head -30\ngear memory-ledger ledger show q && cd src', True, True, False, id='lookup-a-grep-x-head-30-gear-memory-ledger-ledger-show-q-cd-src'),
    pytest.param('G=\'/opt/gear\'; "$G" memory-ledger ledger resolve q', True, True, False, id='lookup-g-opt-gear-g-memory-ledger-ledger-resolve-q'),
    pytest.param("python3 '/opt/scripts/ledger.py' resolve q", True, True, False, id='lookup-python3-opt-scripts-ledger-py-resolve-q'),
    pytest.param('uv run /opt/scripts/ledger.py show q', True, True, False, id='lookup-uv-run-opt-scripts-ledger-py-show-q'),
    pytest.param("bash -c 'gear memory-ledger ledger resolve q'", True, True, False, id='lookup-bash-c-gear-memory-ledger-ledger-resolve-q'),
    pytest.param('echo "$(gear memory-ledger ledger show q)"', True, True, False, id='lookup-echo-gear-memory-ledger-ledger-show-q'),
    pytest.param('f(){ gear memory-ledger ledger "$@"; }; f resolve q', True, True, False, id='lookup-f-gear-memory-ledger-ledger-f-resolve-q'),
    pytest.param('gear memory-ledger ledger resolve -- --help', True, True, False, id='lookup-gear-memory-ledger-ledger-resolve-help'),
    pytest.param('env LEDGER_ROOT=/tmp/fixture python3 /opt/scripts/ledger.py resolve q', True, True, False, id='lookup-env-ledger-root-tmp-fixture-python3-opt-scripts-ledger-py-resolve-q'),
    pytest.param("printf '%s' 'gear memory-ledger ledger resolve q'", False, None, None, id='no-lookup-printf-s-gear-memory-ledger-ledger-resolve-q'),
    pytest.param('f(){ gear memory-ledger ledger resolve q; }; echo ready', False, None, None, id='no-lookup-f-gear-memory-ledger-ledger-resolve-q-echo-ready'),
    pytest.param("cat <<'EOF'\ngear memory-ledger ledger resolve q\nEOF\n", False, None, None, id='no-lookup-cat-eof-gear-memory-ledger-ledger-resolve-q-eof'),
    pytest.param('echo gear memory-ledger ledger resolve q', False, None, None, id='no-lookup-echo-gear-memory-ledger-ledger-resolve-q'),
    pytest.param('GEAR=/opt/gear $GEAR memory-ledger ledger resolve q', False, None, None, id='no-lookup-gear-opt-gear-gear-memory-ledger-ledger-resolve-q'),
    pytest.param("bash -c '$GEAR memory-ledger ledger resolve q'", False, None, None, id='no-lookup-bash-c-gear-memory-ledger-ledger-resolve-q'),
    pytest.param('gear memory-ledger ledger resolve --help', False, True, False, id='no-lookup-gear-memory-ledger-ledger-resolve-help'),
    pytest.param('gear memory-ledger ledger show -h', False, True, False, id='no-lookup-gear-memory-ledger-ledger-show-h'),
    pytest.param('gear memory-ledger ledger new topic', False, True, False, id='no-lookup-gear-memory-ledger-ledger-new-topic'),
    pytest.param('gear memory-ledger ledger save', False, True, False, id='no-lookup-gear-memory-ledger-ledger-save'),
])
def test_visible_lookup(command, lookup, ledger, investigation):
    result = classify("Bash", {"command": command})
    assert result.lookup is lookup
    if ledger is not None:
        assert result.ledger is ledger
    if investigation is not None:
        assert result.investigation is investigation


@pytest.mark.parametrize("tool,inputs,expected", [
    pytest.param('Read', {'file_path': 'README.md'}, True, id='read-read-readme-md'),
    pytest.param('Grep', {}, True, id='read-grep'),
    pytest.param('Glob', {}, True, id='read-glob'),
    pytest.param('WebSearch', {}, True, id='read-websearch'),
    pytest.param('WebFetch', {}, True, id='read-webfetch'),
    pytest.param('mcp__service__find_projects', {}, True, id='read-mcp-service-find-projects'),
    pytest.param('mcp__service__download_file_content', {}, True, id='read-mcp-service-download-file-content'),
    pytest.param('mcp__service__getPage', {}, True, id='read-mcp-service-getpage'),
    pytest.param('mcp__service__search', {}, True, id='read-mcp-service-search'),
    pytest.param('mcp__service__query_database', {}, True, id='read-mcp-service-query-database'),
    pytest.param('Bash', {'command': 'cat source.py'}, True, id='read-bash-cat-source-py'),
    pytest.param('exec_command', {'cmd': 'rg symbol src'}, True, id='read-exec-command-rg-symbol-src'),
    pytest.param('Bash', {'command': "rg --files -g '*.py'"}, True, id='read-bash-rg-files-g-py'),
    pytest.param('Bash', {'command': 'rg symbol'}, True, id='read-bash-rg-symbol'),
    pytest.param('Bash', {'command': "sed -n '1,20p' docs.md"}, True, id='read-bash-sed-n-1-20p-docs-md'),
    pytest.param('Bash', {'command': 'git -C project show HEAD:file.py'}, True, id='read-bash-git-c-project-show-head-file-py'),
    pytest.param('Bash', {'command': 'git diff -- file.py'}, True, id='read-bash-git-diff-file-py'),
    pytest.param('Bash', {'command': 'gh pr view 42 --json body'}, True, id='read-bash-gh-pr-view-42-json-body'),
    pytest.param('Bash', {'command': 'gh api repos/example/project/issues/42'}, True, id='read-bash-gh-api-repos-example-project-issues-42'),
    pytest.param('Bash', {'command': 'curl -s https://example.com/page'}, True, id='read-bash-curl-s-https-example-com-page'),
    pytest.param('Bash', {'command': 'curl --get --data-urlencode q=fixture https://example.com/page'}, True, id='read-bash-curl-get-data-urlencode-q-fixture-https-example-com-page'),
    pytest.param('Bash', {'command': 'wget -qO- https://example.com/page'}, True, id='read-bash-wget-qo-https-example-com-page'),
    pytest.param('Bash', {'command': "psql -c 'SELECT id FROM records'"}, True, id='read-bash-psql-c-select-id-from-records'),
    pytest.param('Bash', {'command': 'aws s3api list-objects --bucket fixture'}, True, id='read-bash-aws-s3api-list-objects-bucket-fixture'),
    pytest.param('Bash', {'command': './read-report.sh'}, True, id='read-bash-read-report-sh'),
    pytest.param('Bash', {'command': 'python inspect_module.py', 'description': 'Read the module source'}, True, id='read-bash-python-inspect-module-py-read-the-module-source'),
    pytest.param('Bash', {'command': 'cat source.py >copy.txt; cat copy.txt'}, True, id='read-bash-cat-source-py-copy-txt-cat-copy-txt'),
    pytest.param('read', {'path': 'src/a.py'}, True, id='read-read-src-a-py'),
    pytest.param('Read', {'file_path': '/x/tasks/b1.output.bak'}, True, id='read-read-x-tasks-b1-output-bak'),
    pytest.param('Bash', {'command': 'cat /x/tasks/b1.output src/a.py'}, True, id='read-bash-cat-x-tasks-b1-output-src-a-py'),
    pytest.param('Bash', {'command': 'tail /x/tasks/b1.output; cat src/a.py', 'description': 'Read task output'}, True, id='read-bash-tail-x-tasks-b1-output-cat-src-a-py-read-task-output'),
    pytest.param('exec_command', {'cmd': 'rg symbol /x/tool-results/a.txt src'}, True, id='read-exec-command-rg-symbol-x-tool-results-a-txt-src'),
    pytest.param('Bash', {'command': 'gh search code memory-ledger --repo example/repo'}, True, id='read-bash-gh-search-code-memory-ledger-repo-example-repo'),
    pytest.param('Bash', {'command': 'gh api -X GET search/issues -f q=memory-ledger'}, True, id='read-bash-gh-api-x-get-search-issues-f-q-memory-ledger'),
    pytest.param('Bash', {'command': 'gh api --method=GET search/issues --raw-field=q=memory-ledger'}, True, id='read-bash-gh-api-method-get-search-issues-raw-field-q-memory-ledger'),
    pytest.param('exec_command', {'cmd': "gh api graphql -f 'query={ viewer { login } }'"}, True, id='read-exec-command-gh-api-graphql-f-query-viewer-login'),
    pytest.param('Bash', {'command': "gh api graphql -F owner=example -f 'query=query { viewer { login } }'"}, True, id='read-bash-gh-api-graphql-f-owner-example-f-query-query-viewer-login'),
    pytest.param('Bash', {'command': 'grep -rn fixture_pattern'}, True, id='read-bash-grep-rn-fixture-pattern'),
    pytest.param('Bash', {'command': 'grep -R fixture_pattern'}, True, id='read-bash-grep-r-fixture-pattern'),
    pytest.param('Bash', {'command': 'grep --recursive fixture_pattern'}, True, id='read-bash-grep-recursive-fixture-pattern'),
    pytest.param('Bash', {'command': 'curl -sG --data-urlencode q=fixture https://example.com/page'}, True, id='read-bash-curl-sg-data-urlencode-q-fixture-https-example-com-page'),
    pytest.param('mcp__plugin_sentry_sentry__search_agent_conversations', {}, True, id='read-mcp-plugin-sentry-sentry-search-agent-conversations'),
    pytest.param('mcp__plugin_sentry_sentry__get_agent_conversation_details', {}, True, id='read-mcp-plugin-sentry-sentry-get-agent-conversation-details'),
    pytest.param('mcp__claude_ai_Notion__notion-search-agents', {}, True, id='read-mcp-claude-ai-notion-notion-search-agents'),
    pytest.param('Write', {'content': 'search query'}, False, id='control-write-or-data-write-search-query'),
    pytest.param('Edit', {}, False, id='control-write-or-data-edit'),
    pytest.param('ToolSearch', {}, False, id='control-write-or-data-toolsearch'),
    pytest.param('mcp__service__tool_search', {}, False, id='control-write-or-data-mcp-service-tool-search'),
    pytest.param('mcp__coordination__get_status', {}, False, id='control-write-or-data-mcp-coordination-get-status'),
    pytest.param('mcp__service__search_tools', {}, False, id='control-write-or-data-mcp-service-search-tools'),
    pytest.param('mcp__service__write_page', {'text': 'get search'}, False, id='control-write-or-data-mcp-service-write-page-get-search'),
    pytest.param('spawn_agent', {}, False, id='control-write-or-data-spawn-agent'),
    pytest.param('wait_agent', {}, False, id='control-write-or-data-wait-agent'),
    pytest.param('request_user_input', {}, False, id='control-write-or-data-request-user-input'),
    pytest.param('Bash', {'command': "printf '%s' 'cat source.py'"}, False, id='control-write-or-data-bash-printf-s-cat-source-py'),
    pytest.param('Bash', {'command': 'git status --short'}, False, id='control-write-or-data-bash-git-status-short'),
    pytest.param('Bash', {'command': 'git diff --stat'}, False, id='control-write-or-data-bash-git-diff-stat'),
    pytest.param('Bash', {'command': 'git diff --check'}, False, id='control-write-or-data-bash-git-diff-check'),
    pytest.param('Bash', {'command': 'printf x | grep x | head -30'}, False, id='control-write-or-data-bash-printf-x-grep-x-head-30'),
    pytest.param('Bash', {'command': 'printf x | rg x'}, False, id='control-write-or-data-bash-printf-x-rg-x'),
    pytest.param('Bash', {'command': 'printf x | grep -n x'}, False, id='control-write-or-data-bash-printf-x-grep-n-x'),
    pytest.param('Bash', {'command': 'grep -e -r'}, False, id='control-write-or-data-bash-grep-e-r'),
    pytest.param('Bash', {'command': 'grep -f pattern-file'}, False, id='control-write-or-data-bash-grep-f-pattern-file'),
    pytest.param('Bash', {'command': 'jq .', 'description': 'Read results'}, False, id='control-write-or-data-bash-jq-read-results'),
    pytest.param('Bash', {'command': "sed -i '' source.py", 'description': 'Read and edit source'}, False, id='control-write-or-data-bash-sed-i-source-py-read-and-edit-source'),
    pytest.param('Bash', {'command': 'pytest tests/test_search.py', 'description': 'Read test results'}, False, id='control-write-or-data-bash-pytest-tests-test-search-py-read-test-results'),
    pytest.param('Bash', {'command': 'gh pr merge 42'}, False, id='control-write-or-data-bash-gh-pr-merge-42'),
    pytest.param('Bash', {'command': 'curl -X POST https://example.com/page'}, False, id='control-write-or-data-bash-curl-x-post-https-example-com-page'),
    pytest.param('Bash', {'command': "psql -c 'DELETE FROM records'"}, False, id='control-write-or-data-bash-psql-c-delete-from-records'),
    pytest.param('Bash', {'command': 'aws s3api put-object --bucket fixture'}, False, id='control-write-or-data-bash-aws-s3api-put-object-bucket-fixture'),
    pytest.param('Bash', {'command': 'gear engine task state current >status.txt; cat status.txt'}, False, id='control-write-or-data-bash-gear-engine-task-state-current-status-txt-cat-status-txt'),
    pytest.param('Bash', {'command': 'gear converge converge status >status.txt; jq . status.txt'}, False, id='control-write-or-data-bash-gear-converge-converge-status-status-txt-jq-status-txt'),
    pytest.param('Read', {'file_path': '/x/tool-results/a.txt'}, False, id='control-write-or-data-read-x-tool-results-a-txt'),
    pytest.param('Read', {'file_path': '/x/tasks/b1.output'}, False, id='control-write-or-data-read-x-tasks-b1-output'),
    pytest.param('Grep', {'pattern': 'x', 'path': '/x/tool-results/a.txt'}, False, id='control-write-or-data-grep-x-x-tool-results-a-txt'),
    pytest.param('read', {'path': '/x/tasks/b1.output'}, False, id='control-write-or-data-read-x-tasks-b1-output-2'),
    pytest.param('Glob', {'pattern': '*.txt', 'path': '/x/tool-results'}, False, id='control-write-or-data-glob-txt-x-tool-results'),
    pytest.param('Bash', {'command': 'tail /x/tasks/b1.output'}, False, id='control-write-or-data-bash-tail-x-tasks-b1-output'),
    pytest.param('Bash', {'command': 'tail /x/tasks/b1.output', 'description': 'Read task output'}, False, id='control-write-or-data-bash-tail-x-tasks-b1-output-read-task-output'),
    pytest.param('exec_command', {'cmd': 'cat /x/tool-results/a.txt'}, False, id='control-write-or-data-exec-command-cat-x-tool-results-a-txt'),
    pytest.param('Bash', {'command': 'rg symbol /x/tool-results/a.txt'}, False, id='control-write-or-data-bash-rg-symbol-x-tool-results-a-txt'),
    pytest.param('Bash', {'command': 'head -n 5 /x/tool-results/a.txt | grep x'}, False, id='control-write-or-data-bash-head-n-5-x-tool-results-a-txt-grep-x'),
    pytest.param('Bash', {'command': 'gh api repos/example/repo/issues --field title=fixture', 'description': 'Read API result'}, False, id='control-write-or-data-bash-gh-api-repos-example-repo-issues-field-title-fixture-read-api-result'),
    pytest.param('Bash', {'command': 'gh api --method=POST repos/example/repo/issues', 'description': 'Read API result'}, False, id='control-write-or-data-bash-gh-api-method-post-repos-example-repo-issues-read-api-result'),
    pytest.param('Bash', {'command': 'gh api -XPOST repos/example/repo/issues', 'description': 'Read API result'}, False, id='control-write-or-data-bash-gh-api-xpost-repos-example-repo-issues-read-api-result'),
    pytest.param('Bash', {'command': "gh api graphql -f 'query=mutation { createIssue(input:{}) { clientMutationId } }'", 'description': 'Read API result'}, False, id='control-write-or-data-bash-gh-api-graphql-f-query-mutation-createissue-input-clientmutationid-read-api-resu'),
    pytest.param('Bash', {'command': 'curl --data-binary @body https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-data-binary-body-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl --data-urlencode q=fixture https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-data-urlencode-q-fixture-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl -XPOST https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-xpost-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl --request=POST https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-request-post-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl -sd fixture https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-sd-fixture-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl -sXPOST https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-sxpost-https-example-com-page-read-api-result'),
    pytest.param('Bash', {'command': 'curl -fsSd fixture https://example.com/page', 'description': 'Read API result'}, False, id='control-write-or-data-bash-curl-fssd-fixture-https-example-com-page-read-api-result'),
])
def test_investigation(tool, inputs, expected):
    assert classify(tool, inputs).investigation is expected


def test_parser_never_executes_or_opens_script(tmp_path):
    marker = tmp_path / "never"
    command = f"echo $(touch {marker}); bash -c 'touch {marker}'; ./read-missing-file.sh"
    classify("Bash", {"command": command})
    assert not marker.exists()
