"""Turn the failures a user can meet into one clear sentence."""
import imaplib

from google.auth.exceptions import TransportError
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error

from .classifier import FatalClassifyError
from .gmail import LoginNeeded

EXPECTED = (LoginNeeded, FatalClassifyError, ValueError, HttpError, imaplib.IMAP4.error,
            OSError, HttpLib2Error, TransportError)


def explain(error: Exception) -> str:
    if isinstance(error, HttpError):
        return f"Eroare Gmail {error.resp.status}: {error.reason}"
    if isinstance(error, (OSError, HttpLib2Error, TransportError)):
        return f"Problemă de rețea sau de fișier: {error}"
    return str(error)
