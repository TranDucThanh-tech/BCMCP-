import argparse
from argparse import ArgumentParser, Namespace

from src.encoders.bcm_problem.bcm_encoder_factory import BCMEncoderFactory
from src.graph.graph import Graph
from src.solvers.bcm_solver import BCMSolver
from src.solvers.cnf.cnf_solver_factory import CnfSolverFactory
from src.solvers.family import SolverFamily, SolverFamilyFactory


def _flag(text) -> bool:
    s = str(text).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    raise argparse.ArgumentTypeError(f"cần true/false hoặc 1/0, nhận {text!r}")


@SolverFamilyFactory.register("cnf")
class CnfFamily(SolverFamily):
    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        """Add CNF solver options to the command-line parser."""
        g = parser.add_argument_group("cnf")
        g.add_argument("--encoder", default="sequential_counter")
        g.add_argument("--sat", default="cadical153", help="engine SAT của PySAT")
        # Mặc định None = không truyền, để encoder dùng giá trị mặc định của chính nó.
        g.add_argument(
            "--break-translation",
            type=_flag,
            default=None,
            help="phá đối xứng tịnh tiến (true/false); bỏ trống = mặc định encoder",
        )
        g.add_argument(
            "--break-reflection",
            type=_flag,
            default=None,
            help="phá đối xứng phản chiếu (true/false); bỏ trống = mặc định encoder",
        )
        g.add_argument(
            "--incremental-mode",
            default=None,
            help="chế độ incremental của encoder (vd order|x, chỉ encoder hỗ trợ "
            "mới nhận, vd order_2); bỏ trống = mặc định encoder",
        )

    @classmethod
    def encoder_options(cls, args: Namespace) -> dict[str, object]:
        """Gom các tùy chọn encoder khác None thành dict truyền xuống constructor."""
        opts = {}
        for key in ("break_translation", "break_reflection"):
            val = getattr(args, key, None)
            if val is not None:
                opts[key] = bool(val)  # spec "x=0/1" có thể ra int
        mode = getattr(args, "incremental_mode", None)
        if mode is not None:
            opts["incremental_mode"] = str(mode)
        return opts

    @classmethod
    def validate(cls, strategy: str, args: Namespace) -> None:
        """Validate a strategy and its encoder options before solver creation.

        Raises:
            ValueError: If the selected options are incompatible with the strategy.
            TypeError: If an encoder option is unsupported.
        """
        solver_cls = CnfSolverFactory.get(strategy)
        opts = cls.encoder_options(args)
        if "incremental_mode" in opts and getattr(
            solver_cls, "ignores_incremental_mode", False
        ):
            raise ValueError(
                f"chiến lược '{strategy}' không dùng incremental_mode "
                f"(mỗi K encode lại từ đầu)"
            )
        BCMEncoderFactory.validate_options(args.encoder, opts)

    @classmethod
    def create(
        cls, strategy: str, graph: Graph, ub: int, lb: int, args: Namespace
    ) -> BCMSolver:
        """Create a CNF solver using the selected strategy and options."""
        return CnfSolverFactory.create(
            strategy,
            graph,
            ub,
            lb,
            encoder_name=args.encoder,
            sat_solver_name=args.sat,
            encoder_options=cls.encoder_options(args),
        )

    @classmethod
    def strategies(cls) -> list[str]:
        """Return the registered CNF solver strategies."""
        return CnfSolverFactory.names()
