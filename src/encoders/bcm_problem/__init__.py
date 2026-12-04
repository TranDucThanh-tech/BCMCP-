# import để các decorator @register chạy
from . import (
    bcm_ladder_encoder as bcm_ladder_encoder,
)
from . import (
    bcm_order_2_encoder as bcm_order_2_encoder,  # -> "order"
)
from . import (
    bcm_order_encoder as bcm_order_encoder,
)
from . import (
    bcm_sequential_counter_encoder as bcm_sequential_counter_encoder,
)
from . import (
    bcm_staircase_encoder as bcm_staircase_encoder,
)
from .bcm_encoder import BCMEncoder  # noqa: F401
from .bcm_encoder_factory import BCMEncoderFactory  # noqa: F401
