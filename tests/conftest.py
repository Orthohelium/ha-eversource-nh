import pytest


@pytest.fixture(autouse=True)
def _custom(request):
    # The recorder fixture must exist before anything creates hass.
    if "recorder_mock" in request.fixturenames:
        request.getfixturevalue("recorder_mock")
    request.getfixturevalue("enable_custom_integrations")
