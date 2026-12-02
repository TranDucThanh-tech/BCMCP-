from src.solvers.registry import Registry
 
 
class CnfSolverFactory(Registry):
    @classmethod
    def create(cls, strategy: str, graph, ub: int, lb: int, *,
               encoder_name: str, sat_solver_name: str,
               encoder_options: dict | None = None):
        # Chỉ truyền encoder_options khi có, để các solver cũ (vd maxsat) có
        # constructor riêng không bị vỡ.
        extra = {"encoder_options": encoder_options} if encoder_options else {}
        return cls.get(strategy)(graph, ub, lb,
                                 encoder_name=encoder_name,
                                 sat_solver_name=sat_solver_name,
                                 **extra)
 