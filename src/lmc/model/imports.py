"""Model composition with explicit data contracts.

A model may import another model under an alias::

    "imports": [{"alias": "pension", "model": "../pension/dbp-fy2020.json",
                 "bind": {"grade": <expr in the importing model>, ...}}]

Rules of the contract:

* every input of the imported model must be bound by an expression of the importing model
  whose type and unit match the imported input declaration;
* the importing model may only reference ``alias.<output>`` for names listed in the imported
  model's ``outputs`` (its public interface);
* the imported model's input ranges, enum values and domain constraints become *contract
  obligations* of the importing model.  They are not assumed; the ``contract`` check verifies
  that the importing model's domain implies them.

The import is expanded into the importing model with every imported symbol prefixed by
``alias.`` so that the evaluator and the SMT compiler need no special handling.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from lmc.model.ast import ModelError
from lmc.paths import normalize


def _rename(expr: Any, mapping: dict[str, str]) -> Any:
    if isinstance(expr, dict):
        out = {k: _rename(v, mapping) for k, v in expr.items()}
        if expr.get("op") == "var" and expr.get("name") in mapping:
            out["name"] = mapping[expr["name"]]
        return out
    if isinstance(expr, list):
        return [_rename(e, mapping) for e in expr]
    return expr


def _vars(expr: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(expr, dict):
        if expr.get("op") == "var":
            out.add(expr["name"])
        for v in expr.values():
            out |= _vars(v)
    elif isinstance(expr, list):
        for e in expr:
            out |= _vars(e)
    return out


def _parent_exprs(raw: dict[str, Any]) -> list[Any]:
    exprs: list[Any] = []
    exprs += [d.get("expr") for d in raw.get("derived", {}).values()]
    exprs += [d.get("expr") for d in raw.get("domain_constraints", [])]
    exprs += [r.get("when") for r in raw.get("rules", [])]
    for imp in raw.get("imports", []):
        exprs += list(imp.get("bind", {}).values())
    return exprs


def expand_imports(raw: dict[str, Any], base_dir: Path | None) -> dict[str, Any]:
    imports = raw.get("imports", [])
    if not imports:
        return raw
    if base_dir is None:
        raise ModelError("imports require the model to be loaded from a file")
    out = copy.deepcopy(raw)
    out.pop("imports")
    out.setdefault("derived", {})
    out.setdefault("constants", {})
    out.setdefault("layers", {})
    out.setdefault("rules", [])
    out.setdefault("sources", {})
    contracts: list[dict[str, Any]] = list(out.get("contracts", []))
    imported_meta: list[dict[str, Any]] = []
    parent_refs = set().union(*(_vars(e) for e in _parent_exprs(raw)))

    for imp in imports:
        alias = imp["alias"]
        if "." in alias or not alias:
            raise ModelError(f"invalid import alias {alias!r}")
        path = normalize(base_dir / imp["model"])
        sub_bytes = path.read_bytes()
        sub = json.loads(sub_bytes)
        sub = expand_imports(sub, path.parent)
        public = set(sub.get("outputs", []))
        for ref in parent_refs:
            if ref.startswith(alias + "."):
                name = ref[len(alias) + 1:]
                if name not in public:
                    raise ModelError(f"import {alias}: {name!r} is not a public output of "
                                     f"{sub.get('model_id')} (outputs: {sorted(public)})")
        names = (list(sub.get("inputs", {})) + list(sub.get("constants", {}))
                 + list(sub.get("derived", {})) + list(sub.get("layers", {})))
        mapping = {n: f"{alias}.{n}" for n in names}
        bind = imp.get("bind", {})
        missing = set(sub.get("inputs", {})) - set(bind)
        extra = set(bind) - set(sub.get("inputs", {}))
        if missing or extra:
            raise ModelError(f"import {alias}: unbound inputs {sorted(missing)}, "
                             f"unknown bindings {sorted(extra)}")
        src_map = {sid: f"{alias}:{sid}" for sid in sub.get("sources", {})}
        for sid, s in sub.get("sources", {}).items():
            out["sources"][src_map[sid]] = s

        def srcs(obj: dict[str, Any], src_map: dict[str, str] = src_map) -> list[str]:
            return [src_map[s] for s in obj.get("sources", [])]

        for n, d in sub.get("inputs", {}).items():
            typ = d["type"]
            entry: dict[str, Any] = {
                "type": typ, "expr": bind[n],
                "description": f"[contract] {alias}.{n} bound by importing model: "
                               f"{d.get('description', '')}",
                "sources": srcs(d) or list(imp.get("sources", [])),
            }
            if typ == "Enum":
                entry["values"] = d["values"]
            elif typ != "Bool":
                entry["unit"] = d.get("unit", "1")
            out["derived"][mapping[n]] = entry
            var = {"op": "var", "name": mapping[n]}
            if d.get("min") is not None:
                contracts.append({"id": f"{alias}.range:{n}.min", "import": alias,
                                  "reason": f"{alias} input {n} >= {d['min']}",
                                  "expr": {"op": "ge", "args": [
                                      var, {"op": "const", "value": d["min"],
                                            "unit": d.get("unit", "1")}]}})
            if d.get("max") is not None:
                contracts.append({"id": f"{alias}.range:{n}.max", "import": alias,
                                  "reason": f"{alias} input {n} <= {d['max']}",
                                  "expr": {"op": "le", "args": [
                                      var, {"op": "const", "value": d["max"],
                                            "unit": d.get("unit", "1")}]}})
        for n, d in sub.get("constants", {}).items():
            out["constants"][mapping[n]] = {**d, "sources": srcs(d)}
        for n, d in sub.get("derived", {}).items():
            out["derived"][mapping[n]] = {**d, "expr": _rename(d["expr"], mapping),
                                          "sources": srcs(d)}
        for n, d in sub.get("layers", {}).items():
            out["layers"][mapping[n]] = d
        for r in sub.get("rules", []):
            out["rules"].append({**r, "id": f"{alias}.{r['id']}", "layer": mapping[r["layer"]],
                                 "when": _rename(r["when"], mapping),
                                 "overrides": [f"{alias}.{o}" for o in r.get("overrides", [])],
                                 "sources": srcs(r)})
        for c in sub.get("domain_constraints", []):
            contracts.append({"id": f"{alias}.{c['id']}", "import": alias,
                              "reason": c.get("reason", ""),
                              "expr": _rename(c["expr"], mapping)})
        for c in sub.get("contracts", []):
            contracts.append({**c, "id": f"{alias}.{c['id']}",
                              "expr": _rename(c["expr"], mapping)})
        imported_meta.append({
            "alias": alias, "model_id": sub.get("model_id"), "version_id": sub.get("version_id"),
            "path": str(path), "outputs": sorted(public),
            "assumptions": sub.get("assumptions", []),
            "unsupported_cases": sub.get("unsupported_cases", []),
        })
        out.setdefault("assumptions", [])
        out["assumptions"] = list(out["assumptions"]) + [
            {**a, "id": f"{alias}.{a.get('id', '')}"} for a in sub.get("assumptions", [])
        ]
    out["contracts"] = contracts
    out["imported_models"] = imported_meta
    return out
