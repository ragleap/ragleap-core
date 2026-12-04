"""ragleap-phone: a media layer for phone calls over RTP (G.711). Pre-alpha: no SIP signalling, no backends, never tried against a real PBX or trunk."""

from .adapter import Adapter, Call, Capabilities, Event, EVENT_KINDS, new_call_id
from .audiopath import InboundAudio, LAWS, OutboundAudio
from .endpoint import EndpointConfig, RtpCall
from .frame import Frame
from .resample import Resampler, SUPPORTED_RATE_PAIRS
from .udp import RtpMediaEndpoint

__version__ = "0.1.0"
__all__ = ["Adapter", "Call", "Capabilities", "EndpointConfig", "Event", "EVENT_KINDS", "Frame", "InboundAudio", "LAWS",
           "OutboundAudio", "Resampler", "RtpCall", "RtpMediaEndpoint", "SUPPORTED_RATE_PAIRS", "new_call_id", "__version__"]
