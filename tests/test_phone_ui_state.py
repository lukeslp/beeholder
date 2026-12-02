import importlib.util
import json
from pathlib import Path


spec = importlib.util.spec_from_file_location("phone_ui_state", Path(__file__).parents[1] / "tools/phone_ui_state.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def test_recovery_screen_suppresses_all_nodes_and_values():
    xml = '<hierarchy><node text="Save this passphrase"/><node text="synthetic-secret-sentinel"/></hierarchy>'
    result = ui.summarize(xml)
    assert result["sensitive_screen"] is True
    assert "nodes" not in result
    assert "synthetic-secret-sentinel" not in json.dumps(result)


def test_password_field_suppresses_all_content_without_a_label():
    xml = '<hierarchy><node password="true" text="synthetic-secret-sentinel"/></hierarchy>'
    assert "synthetic-secret-sentinel" not in json.dumps(ui.summarize(xml))


def test_conversation_and_transcript_screens_suppress_titles_and_content():
    for label in ("Recent Conversations", "Transcript", "Suggested To-Do's", "Recent summaries",
                  "All summaries", "Summary", "Notes", "All to-dos", "Tasks to review"):
        xml = f'<hierarchy><node text="{label}"/><node text="synthetic-private-sentinel"/></hierarchy>'
        assert "synthetic-private-sentinel" not in json.dumps(ui.summarize(xml))


def test_developer_credentials_suppress_all_content():
    for label in ("API key", "access_token", "Private Key", "mnemonic", "Seal token", "ctrKey", "RTB key"):
        xml = f'<hierarchy><node text="{label}"/><node text="synthetic-secret-sentinel"/></hierarchy>'
        result = ui.summarize(xml)
        assert result["sensitive_screen"] is True
        assert "synthetic-secret-sentinel" not in json.dumps(result)


def test_normal_setup_preserves_controls_but_redacts_identifiers():
    xml = '<hierarchy><node text="Connect Bee" clickable="true" bounds="[0,0][20,20]"/><node text="AA:BB:CC:DD:EE:FF"/><node text="123456"/><node text="person@example.test"/></hierarchy>'
    result = ui.summarize(xml)
    text = json.dumps(result)
    assert result["sensitive_screen"] is False
    assert "Connect Bee" in text
    assert "AA:BB:CC" not in text and "123456" not in text and "person@example" not in text


def test_browser_ticket_in_an_address_bar_suppresses_the_whole_screen():
    xml='<hierarchy><node text="127.0.0.1:18741/freebee/#ticket=synthetic-one-use"/><node text="Synthetic source"/></hierarchy>'
    result=ui.summarize(xml)
    assert result['sensitive_screen'] and 'nodes' not in result
    assert 'synthetic-one-use' not in json.dumps(result)


def test_unlabeled_recovery_words_and_long_word_runs_fail_closed():
    xml = ('<hierarchy><node text="Recovery words"/>'
           '<node text="alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima"/></hierarchy>')
    result = ui.summarize(xml)
    assert result["sensitive_screen"] is True and "nodes" not in result
    assert "alpha bravo" not in json.dumps(result)


def test_editable_or_credential_widget_content_suppresses_the_screen():
    for attrs in ('editable="true" text="synthetic-secret-sentinel"',
                  'class="android.widget.EditText" text="synthetic-secret-sentinel"',
                  'resource-id="com.example:id/password" text="synthetic-secret-sentinel"'):
        xml = f'<hierarchy><node text="Settings"/><node {attrs}/></hierarchy>'
        result = ui.summarize(xml)
        assert result["sensitive_screen"] is True
        assert "synthetic-secret-sentinel" not in json.dumps(result)


def test_short_normal_controls_still_render_and_long_opaque_values_are_redacted():
    xml = ('<hierarchy><node text="Connect Bee" clickable="true"/>'
           '<node text="synthetic_value_' + "a" * 40 + '"/></hierarchy>')
    result = ui.summarize(xml)
    text = json.dumps(result)
    assert result["sensitive_screen"] is False
    assert "Connect Bee" in text
    assert "synthetic_value_" not in text
