from pathlib import Path

from src.graph.graph import Graph
from src.graph.vertex import Vertex


class GraphReader:
    """Đọc đồ thị từ file .txt (định dạng 'band') hoặc .col (DIMACS).

    Định dạng 'band' (như cũ):
        p band n m
        n vertex_id weight
        e u v weight

    Định dạng DIMACS .col:
        c comment
        p edge n m          (cũng chấp nhận 'p col n m')
        e u v               (không có trọng số cạnh)

    File .col không có trọng số nên dùng giá trị mặc định:
        - trọng số đỉnh   = default_vertex_weight (mặc định 1)
        - trọng số cạnh   = default_edge_weight   (mặc định 0)
    Nếu file .col có thêm dòng 'n id weight' hoặc 'e u v weight' thì các giá
    trị đó được ưu tiên hơn giá trị mặc định.
    """

    _BAND_TYPES = {"band"}
    _COL_TYPES = {"edge", "col", "edges"}

    def __init__(
        self,
        file_path: str | Path,
        default_vertex_weight: int = 1,
        default_edge_weight: int = 0,
    ):
        self._file_path = Path(file_path)
        self._default_vertex_weight = default_vertex_weight
        self._default_edge_weight = default_edge_weight

    def read(self) -> Graph:
        if not self._file_path.is_file():
            raise FileNotFoundError(
                f"File not found: {self._file_path}"
            )

        vertex_weights: dict[int, int] = {}
        edge_records: list[tuple[int, int, int]] = []

        expected_vertices = None
        expected_edges = None
        graph_type = None

        with self._file_path.open(
            "r",
            encoding="utf-8"
        ) as file:
            for line_number, raw_line in enumerate(file, start=1):
                line = raw_line.strip()

                if not line or line.startswith("#"):
                    continue

                if line.startswith("%"):   # một số file .col kết thúc bằng '%'
                    continue

                parts = line.split()

                try:
                    record_type = parts[0]
                    if record_type == "c":
                        continue

                    elif record_type == "p":
                        if len(parts) != 4:
                            raise ValueError(
                                "Expected format: p edge n m  (or: p band n m)"
                            )

                        graph_type = parts[1].lower()
                        if graph_type not in self._BAND_TYPES | self._COL_TYPES:
                            raise ValueError(
                                f"Unsupported graph type: {parts[1]}"
                            )

                        if expected_vertices is not None:
                            raise ValueError(
                                "Duplicate graph header."
                            )

                        expected_vertices = int(parts[2])
                        expected_edges = int(parts[3])

                        if expected_vertices <= 0:
                            raise ValueError(
                                "Vertex count must be positive."
                            )

                        if expected_edges < 0:
                            raise ValueError(
                                "Edge count must be non-negative."
                            )

                    elif record_type == "n":
                        if len(parts) != 3:
                            raise ValueError(
                                "Expected format: n vertex_id weight"
                            )

                        vertex_id = int(parts[1])
                        weight = int(parts[2])

                        if vertex_id <= 0:
                            raise ValueError(
                                "Vertex ID must be positive."
                            )

                        if weight <= 0:
                            raise ValueError(
                                "Vertex weight must be positive."
                            )

                        if vertex_id in vertex_weights:
                            raise ValueError(
                                f"Duplicate vertex: {vertex_id}"
                            )

                        vertex_weights[vertex_id] = weight

                    elif record_type == "e":
                        if len(parts) == 3:          # .col: e u v
                            u = int(parts[1])
                            v = int(parts[2])
                            weight = self._default_edge_weight
                        elif len(parts) == 4:        # band: e u v weight
                            u = int(parts[1])
                            v = int(parts[2])
                            weight = int(parts[3])
                        else:
                            raise ValueError(
                                "Expected format: e u v  (or: e u v weight)"
                            )

                        if u <= 0 or v <= 0:
                            raise ValueError(
                                "Vertex IDs must be positive."
                            )

                        if weight < 0:
                            raise ValueError(
                                "Edge weight must be non-negative."
                            )

                        edge_records.append((u, v, weight))

                    else:
                        raise ValueError(
                            f"Unknown record type: {record_type}"
                        )

                except (ValueError, IndexError) as exc:
                    raise ValueError(
                        f"Invalid data at line {line_number}: "
                        f"{line}\nReason: {exc}"
                    ) from exc

        if expected_vertices is None:
            raise ValueError("Missing graph header.")

        # Quyết định theo dòng header (p band / p edge), không theo đuôi file:
        # file .col của bạn có header "p band" nên vẫn được kiểm tra chặt.
        is_band = graph_type in self._BAND_TYPES
        expected_ids = set(range(1, expected_vertices + 1))

        if is_band:
            # Định dạng band: kiểm tra chặt như cũ.
            if len(edge_records) != expected_edges:
                raise ValueError(
                    f"Expected {expected_edges} edges, "
                    f"but found {len(edge_records)}."
                )

            if set(vertex_weights) != expected_ids:
                raise ValueError(
                    "Vertex IDs must be exactly "
                    f"1 through {expected_vertices}."
                )
        else:
            # Định dạng .col: đỉnh không khai báo dùng trọng số mặc định.
            unknown = set(vertex_weights) - expected_ids
            if unknown:
                raise ValueError(
                    f"Vertex IDs out of range 1..{expected_vertices}: "
                    f"{sorted(unknown)[:5]}"
                )
            for vertex_id in expected_ids:
                vertex_weights.setdefault(vertex_id, self._default_vertex_weight)

        for u, v, _ in edge_records:
            if u not in expected_ids or v not in expected_ids:
                raise ValueError(
                    f"Edge ({u}, {v}) references an invalid vertex."
                )

        graph = Graph()

        for vertex_id in range(1, expected_vertices + 1):
            graph.add_vertex(
                Vertex(
                    id=vertex_id,
                    weight=vertex_weights[vertex_id]
                )
            )

        # File .col thường liệt kê cạnh trùng (cả u-v lẫn v-u): gộp lại,
        # giữ trọng số lớn nhất. Bỏ qua self-loop.
        merged: dict[tuple[int, int], int] = {}
        for u, v, weight in edge_records:
            if u == v:
                continue  # Skip self-loops
            key = (u, v) if u < v else (v, u)
            merged[key] = max(weight, merged.get(key, weight))

        for (u, v), weight in merged.items():
            graph.add_edge(u, v, weight)

        return graph