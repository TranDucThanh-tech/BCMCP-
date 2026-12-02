import inspect

from src.bcm.bcm_problem import BCMProblem


class BCMEncoderFactory:
  _registry = {}

  @classmethod
  def register(cls, name: str):
    def decorator(encoder_cls):
      cls._registry[name.lower()] = encoder_cls
      return encoder_cls

    return decorator

  @classmethod
  def names(cls):
    return sorted(cls._registry)

  @classmethod
  def validate_options(cls, name: str, options: dict) -> dict:
    """Kiểm tra và chuẩn hóa tùy chọn cho encoder `name`; trả về dict đã làm sạch.

    - Tham số encoder không hỗ trợ -> TypeError rõ ràng (cố ý không dùng ValueError vì
      IterativeBCMSolver.run coi ValueError là "UB không hợp lệ").
    - Encoder không có incremental_mode (ladder, order) luôn giải kiểu "order", nên
      incremental_mode="order" hợp lệ và được bỏ đi (tương đương không truyền);
      các giá trị khác (vd "x") bị từ chối.
    """
    encoder_cls = cls._registry.get(name.lower())
    if not encoder_cls:
      raise ValueError(f"Không tìm thấy encoder với tên: '{name}'")

    options = dict(options or {})
    if not options:
      return options

    params = inspect.signature(encoder_cls.__init__).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
      return options

    accepted = {k for k in params if k not in ("self", "bcm_problem")}
    if "incremental_mode" not in accepted and options.get("incremental_mode") == "order":
      del options["incremental_mode"]

    unknown = sorted(set(options) - accepted)
    if unknown:
      raise TypeError(
        f"Encoder '{name}' không hỗ trợ tham số {unknown}; "
        f"các tham số hợp lệ: {sorted(accepted)}"
      )
    return options

  @classmethod
  def create(cls, name: str, bcm_problem: BCMProblem, **options):
    """Khởi tạo encoder tương ứng và truyền bcm_problem vào.

    options: tham số thêm cho constructor (break_translation, break_reflection,
    incremental_mode, ...), được kiểm tra bởi validate_options.
    """
    options = cls.validate_options(name, options)
    return cls._registry[name.lower()](bcm_problem, **options)