"""A History write cannot grant permission to repeat an unsent dictation."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from samsara import paste_again


@pytest.mark.parametrize('status', ['pending', 'success', 'recovered'])
def test_streaming_history_does_not_replace_sent_text(status):
    app = SimpleNamespace(_paste_again_text='Prior confirmed delivery.')
    paste_again.remember_history(app, {'mode': 'streaming', 'status': status,
                                     'display_text': 'Unsaved-to-editor synthetic text.'})
    assert paste_again.last_text(app) == 'Prior confirmed delivery.'


def test_fresh_process_does_not_reconstruct_delivery_from_history():
    query = Mock(return_value=[{'mode': 'streaming', 'status': 'success',
                                'display_text': 'Unsaved-to-editor synthetic text.'}])
    app = SimpleNamespace(history_store=SimpleNamespace(query=query))
    assert paste_again.last_text(app) == ''
    query.assert_not_called()
