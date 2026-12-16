# encoding: utf-8

# SPDX-FileCopyrightText: 2024 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later


from __future__ import annotations

import json
import os
import site
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
try:
    from qx_utilities.general import exceptions as ge
except ModuleNotFoundError:
    from general import exceptions as ge
# where extensions live is answered in one place, by a module that imports
# nothing from QuNex -- `general/extensions.py` needs the same answer while this
# module is still being imported, so it cannot ask this one. Re-exported here
# because this is where callers have always found it
from qx_extension_paths import (  # noqa: F401
    EXTENSION_FOLDERS_ENV,
    EXTENSION_FOLDERS_ENV_DEPRECATED,
    _split_env_path_list,
    _warn,
    _warned,
    extension_folders,
    ENVIRONMENT_STAMP,
    environment_fingerprint,
    extension_package_folder,
    extension_search_roots,
    overridden_extension_folders,
)


DEFAULT_CORE_REGISTRY_BASENAME = "qx_commands.yaml"
DEFAULT_EXTENSION_REGISTRY_FILENAME = "qx_commands.yaml"


@dataclass(frozen=True)
class ArgInfo:
    name: str
    type: Optional[str] = None
    default: Optional[str] = None
    description: Optional[str] = None  # short: up to first empty line


@dataclass(frozen=True)
class CommandInfo:
    name: str
    aliases: Tuple[str, ...]
    path: str
    language: str
    call: Optional[str]
    description: Optional[str]
    type: Optional[str]
    args: Tuple[ArgInfo, ...]        # ordered by function signature
    options: Tuple[ArgInfo, ...]     # populated only if signature has 'options'
    returns: Tuple[ArgInfo, ...]     # ordered as listed in Returns:
    origin: str
    # optional `logging:` from the qx_command block: none|comlog|runlog|both.
    # None means the command states nothing and the settings files decide.
    logging: Optional[str] = None
    # what this command displaced when the registries were merged, when it
    # displaced anything: the origin of the record it replaced. Set at merge,
    # so that a run can say it is not running the command it appears to be
    overrides: Optional[str] = None
    # the folder the registry carrying this command was loaded from: the
    # extension folder for an extension command, $QUNEXPATH for a core one.
    # Filled in at load and never written to the yaml, so an extension that is
    # moved or installed elsewhere still resolves. `run_bash` finds the script
    # under it; python and matlab commands are found through `sys.path` and
    # `MATLABPATH` instead.
    root: Optional[str] = None


@dataclass(frozen=True)
class Registry:
    version: int
    generated_at: str
    source_id: str
    commands: Tuple[CommandInfo, ...]


class Command:
    """Runtime wrapper: exposes CommandInfo fields + lazy loading helpers."""
    __slots__ = ("info", "_registry")

    def __init__(self, info: CommandInfo, registry: "CommandRegistry") -> None:
        self.info = info
        self._registry = registry

    def __getattr__(self, name: str) -> Any:
        # Delegate attribute access to the underlying CommandInfo
        return getattr(self.info, name)

    def load_callable(self) -> Callable:
        return self._registry.load_callable(self.info)

    def has_arg(self, name: str) -> bool:
        return any(arg.name == name for arg in self.args)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def registry_from_obj(obj: Dict[str, Any], root: Optional[str | Path] = None) -> Registry:
    cmds: List[CommandInfo] = []
    root = str(root) if root is not None else None
    source_id = (obj.get("source") or {}).get("id", "unknown")
    generated_at = obj.get("generated_at") or ""
    version = int(obj.get("version") or 1)

    def load_args(lst: list[dict[str, Any]]) -> Tuple[ArgInfo, ...]:
        return tuple(
            ArgInfo(
                name=a.get("name"),
                type=a.get("type"),
                default=a.get("default"),
                description=a.get("description"),
            )
            for a in (lst or [])
        )

    for c in obj.get("commands", []):
        cmds.append(
            CommandInfo(
                name=c["name"],
                aliases=tuple(c.get("aliases") or ()),
                path=c["path"],
                language=c.get("language", "python"),
                call=c.get("call"),
                description=c.get("description"),
                type=c.get("type"),
                args=load_args(c.get("args") or []),
                options=load_args(c.get("options") or []),
                returns=load_args(c.get("returns") or []),
                origin=c.get("origin", source_id),
                logging=c.get("logging"),
                root=root,
            )
        )

    return Registry(version=version, generated_at=generated_at, source_id=source_id, commands=tuple(cmds))


def read_registry_file(path: Path) -> Dict[str, Any]:
    path = path.resolve()
    data = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
    except ImportError:
        return json.loads(data)

    # only the import falls back to JSON; a YAML syntax error must surface as a
    # YAML error rather than a confusing JSON one.
    # CSafeLoader (libyaml) is ~10x faster and this is parsed on every gmri call.
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(data, Loader=loader)


def load_registry_yaml(path: str | Path) -> Registry:
    # the registry file sits at the root of what it describes -- <ext>/qx_commands.yaml
    # for an extension, $QUNEXPATH/qx_commands.yaml for core -- so its folder is the
    # root every command in it is resolved against
    path = Path(path)
    return registry_from_obj(read_registry_file(path), root=path.parent)


def merge_registries(
    base: Registry,
    overlays: List[Registry],
) -> Tuple[Registry, Dict[str, CommandInfo]]:
    # override by command name
    by_name: Dict[str, CommandInfo] = {c.name: c for c in base.commands}
    for reg in overlays:
        for c in reg.commands:
            # a command standing in for one already known keeps a note of what
            # it displaced. The record the merge keeps is otherwise the only
            # trace: the call echo, the parameter table and the runlog all name
            # the command, which is the same name either way
            displaced = by_name.get(c.name)
            if displaced is not None and displaced.origin != c.origin:
                c = replace(c, overrides=displaced.origin)
            by_name[c.name] = c

    merged_cmds = list(by_name.values())

    # token map (names + aliases must be globally unique)
    token_map: Dict[str, CommandInfo] = {}
    for c in merged_cmds:
        for t in (c.name,) + c.aliases:
            if t in token_map:
                prev = token_map[t]
                raise ge.CommandFailed('merge_registries',
                    f"After merge, token '{t}' is ambiguous.\n"
                    f"Used by: {prev.name} ({prev.origin})\n"
                    f"Also by: {c.name} ({c.origin})"
                )
            token_map[t] = c

    merged = Registry(
        version=max([base.version] + [r.version for r in overlays] or [1]),
        generated_at=_now_utc_iso(),
        source_id=base.source_id,
        commands=tuple(sorted(merged_cmds, key=lambda x: x.name)),
    )
    return merged, token_map


def load_python_callable(command: CommandInfo):
    if command.language != "python":
        raise ge.CommandFailed('load_python_callable', f"Not a python command: {command.language}")

    mod_path, _, fn_name = command.path.rpartition(".")
    if not mod_path:
        raise ge.CommandFailed('load_python_callable', f"Invalid python command.path: {command.path}")
    import importlib

    extension = Path(command.root) if command.origin.startswith("extension:") and command.root else None
    if extension is not None:
        _add_extension_packages(extension)

    try:
        mod = importlib.import_module(mod_path)
    except ModuleNotFoundError as e:
        missing = (e.name or "").split(".")[0]
        if extension is None or not missing or _is_own_module(extension, missing):
            raise
        name = extension.name[len("qx_"):]
        raise ge.CommandFailed(
            'load_python_callable',
            f"Extension '{name}' needs the python package providing '{missing}', which is not installed",
            f"Install the extension's dependencies with: "
            f"qunex install_qx_extension_dependencies --extensions={name}",
            f"They go into {extension_package_folder(extension)}, for this interpreter ({sys.executable}).",
        ) from e
    return getattr(mod, fn_name)


def _add_extension_packages(extension: Path) -> None:
    """
    Put an extension's own dependencies on `sys.path`, in front of QuNex's.

    Done when one of its commands is about to be imported and not when the
    extensions are loaded, so a core command never sees an extension's
    packages and one extension's command sees only its own. In front of
    site-packages (behind the standard library) because the folder holds
    either packages QuNex lacks, where the order changes nothing, or the
    versions the extension needs in place of QuNex's, which have to win. Every
    command runs in a process of its own, so that reaches no other command.
    `addsitedir` is used for its handling of `.pth` files, and what it appends
    is moved forward.
    """
    folder = extension_package_folder(extension)
    if not folder.is_dir() or str(folder) in sys.path:
        return

    loaded = sorted(name for name in _top_level_names(folder) if name in sys.modules)
    if loaded:
        raise ge.CommandFailed(
            'load_python_callable',
            f"Extension '{extension.name[len('qx_'):]}' brings its own version of "
            f"{', '.join(loaded)}, already imported in this process",
            f"A package that is imported before the command is dispatched can not be replaced. "
            f"Remove it from {folder} or report this as a QuNex issue.",
        )

    _check_environment_stamp(extension, folder)

    before = list(sys.path)
    site.addsitedir(str(folder))
    added = [p for p in sys.path if p not in before]
    first_site = next((i for i, p in enumerate(before) if p.endswith(("site-packages", "dist-packages"))), len(before))
    sys.path[:] = before[:first_site] + added + before[first_site:]


def _check_environment_stamp(extension: Path, folder: Path) -> None:
    """
    Warn when the folder was installed against other packages than these.

    Only a warning: the packages may well still work, and when they do not the
    error they cause comes with this line ahead of it. A folder without a stamp
    was not filled by the install command, and is taken as it is.
    """
    stamp = folder / ENVIRONMENT_STAMP
    if stamp.is_file() and stamp.read_text().strip() != environment_fingerprint():
        name = extension.name[len("qx_"):]
        _warn(
            f"the python packages of extension '{name}' were installed for a different set of "
            f"QuNex's packages than this one. If its commands fail, reinstall them with: "
            f"qunex install_qx_extension_dependencies --extensions={name}"
        )


def _top_level_names(folder: Path) -> List[str]:
    """The importable top-level names a package folder provides."""
    names = []
    for entry in folder.iterdir():
        if entry.name.endswith((".dist-info", ".data")) or entry.name in ("bin", "__pycache__", ENVIRONMENT_STAMP):
            continue
        names.append(entry.name.split(".")[0])
    return names


def _is_own_module(extension: Path, module: str) -> bool:
    """Whether `module` is the extension's own code, not a dependency of it."""
    python = extension / "python"
    return (python / module).is_dir() or (python / f"{module}.py").is_file()


def discover_extension_registries(
    *,
    registry_filename: str = DEFAULT_EXTENSION_REGISTRY_FILENAME,
    require_registry_file: bool = True,
) -> List[Tuple[str, Path]]:
    """
    Find extension registries at:
      <root>/qx_<name>/<registry_filename>

    Returns: [("extension:<name>", Path(.../qx_<name>/qx_commands.yaml)), ...]

    The copy of an extension is the one `extension_folders()` takes its code
    from, whether or not its registry is built: the registry of a copy it
    overrides would list commands that are then imported from another folder.
    """
    found: List[Tuple[str, Path]] = []

    for ext_dir in extension_folders():
        ext_name = ext_dir.name[len("qx_") :].strip()
        if not ext_name:
            continue
        reg_path = ext_dir / registry_filename
        if require_registry_file and not reg_path.exists():
            _warn_registry_not_built(ext_dir, registry_filename)
            continue
        found.append((f"extension:{ext_name}", reg_path))

    return sorted(found, key=lambda x: x[0])


def _warn_registry_not_built(extension: Path, registry_filename: str) -> None:
    """
    Say that an extension's commands are gone because the copy that is used has
    no registry, when a copy it overrides has one and would have provided them.
    """
    for copy in overridden_extension_folders():
        if copy.name == extension.name and (copy / registry_filename).exists():
            name = extension.name[len("qx_"):]
            _warn(
                f"extension '{name}' is taken from {extension}, which has no command registry and "
                f"overrides the copy in {copy}. Its commands are not available until you run: "
                f"qunex build_qx_extensions --extensions={name}"
            )
            return


def load_qx_registry(
    *,
    core_registry_path: Optional[str | Path] = None,
    extension_registry_filename: str = DEFAULT_EXTENSION_REGISTRY_FILENAME,
    require_extension_registry: bool = True,
) -> Tuple[Registry, Dict[str, CommandInfo]]:
    """
    Load core from $QUNEXPATH/qx_commands.yaml, then discover & merge extension registries.

    Without $QUNEXPATH the core registry is the one of the tree this module is
    in, so QuNex imported without the suite's environment still finds its
    commands.
    """
    if core_registry_path is None:
        qunexpath = os.environ.get("QUNEXPATH", "").strip()
        root = Path(qunexpath) if qunexpath else Path(__file__).resolve().parents[1]
        core_registry_path = root / DEFAULT_CORE_REGISTRY_BASENAME

    core_registry_path = Path(core_registry_path).resolve()
    if not core_registry_path.exists():
        raise ge.CommandError('load_qx_registry', f"Core registry not found: {core_registry_path}")

    core = load_registry_yaml(core_registry_path)

    exts = discover_extension_registries(
        registry_filename=extension_registry_filename,
        require_registry_file=require_extension_registry,
    )
    overlay_regs = [load_registry_yaml(p) for _id, p in exts]

    return merge_registries(core, overlay_regs)


CommandRef = Union[str, CommandInfo, Command]


class CommandRegistry:
    """
    Queryable registry wrapper around a merged Registry + token_map.

    Note:
      - No `com` stored. Use `load_callable()` for python commands.
      - token_map maps command name OR alias -> CommandInfo (input)
    """

    def __init__(
        self,
        registry: Registry,
        token_map: Dict[str, CommandInfo],
        *,
        core_registry_path: Optional[Path] = None,
        extension_registry_filename: str = DEFAULT_EXTENSION_REGISTRY_FILENAME,
        require_extension_registry: bool = True,
    ) -> None:
        self._registry = registry

        # for reload()
        self._core_registry_path = core_registry_path
        self._extension_registry_filename = extension_registry_filename
        self._require_extension_registry = require_extension_registry

        # cache for python callables: path -> callable
        self._callable_cache: Dict[str, Callable] = {}

        # ---- NEW: build runtime Command wrappers

        # Unique Command wrappers by canonical name
        self._commands_by_name: Dict[str, Command] = {
            info.name: Command(info, self) for info in registry.commands
        }

        # Token map: name + aliases -> Command wrapper
        self._commands_by_token: Dict[str, Command] = {}
        for token, info in token_map.items():
            cmd = self._commands_by_name.get(info.name)
            if cmd is None:
                # Should not happen unless registry/token_map are inconsistent
                continue
            self._commands_by_token[token] = cmd

    # -------------------------
    # basic container behavior
    # -------------------------

    def __len__(self) -> int:
        return len(self._registry.commands)

    def __contains__(self, name_or_alias: str) -> bool:
        return name_or_alias in self._commands_by_token

    @property
    def registry(self) -> Registry:
        return self._registry

    # -------------------------
    # lookups
    # -------------------------

    def get(self, name_or_alias: str, default: Optional[Command] = None) -> Optional[Command]:
        return self._commands_by_token.get(name_or_alias, default)

    def require(self, name_or_alias: str) -> Command:
        cmd = self.get(name_or_alias)
        if cmd is None:
            raise ge.CommandFailed('CommandRegistry.require', f"Unknown command: {name_or_alias}")
        return cmd

    # -------------------------
    # iteration & filtering
    # -------------------------

    def iter(self, *, language: Optional[str] = None, origin: Optional[str] = None, type: Optional[str] = None):
        for cmd in self._commands_by_name.values():
            info = cmd.info
            if language is not None and info.language != language:
                continue
            if origin is not None and info.origin != origin:
                continue
            if type is not None and info.type != type:
                continue
            yield cmd

    # -------------------------
    # export helpers
    # -------------------------

    def gmri_commands(self) -> List[str]:
        """
        The commands `gmri` runs, which is every command it knows of,
        each under its name and under every alias it declares.

        `bin/qunex.sh` hands over everything this reports and handles the rest
        itself, so this function is the routing: the wrappers for the bash
        commands are still in that file and are simply no longer reached.

        The aliases are here because this is a routing table rather than a
        listing. Reporting names alone meant `bin/qunex.sh` did not recognise
        an alias and answered "Requested command is not supported", while
        `gmri` -- which resolves through the registry's token map -- ran it.
        The tokens are unique across the merged registry by construction, so
        nothing here can shadow a command's name.
        """
        return [token for c in self.iter() for token in (c.name,) + c.aliases]

    def to_qunex_list(self) -> List[Tuple[str, str, Optional[str], str]]:
        """
        List of (name, path, description, language) for every command.

        Note: path is:
          - python: dotted module.func
          - matlab: relative .m path
          - r: TBD
        """
        return [(c.name, c.path, c.description, c.language) for c in self.iter()]

    # -------------------------
    # python callable resolution
    # -------------------------

    def load_callable(self, cmd: CommandRef) -> Callable:
        """
        For python commands only: lazily import and return the function.

        Accepts:
        - command name/alias (str)
        - Command (wrapper)
        - CommandInfo
        """
        if isinstance(cmd, str):
            info = self.require(cmd).info          # require() returns Command
        elif isinstance(cmd, Command):
            info = cmd.info
        else:
            info = cmd                              # CommandInfo

        if info.language != "python":
            raise ge.CommandFailed('CommandRegistry.load_callable', "command not python",
                f"Cannot load callable for non-python command: {info.name} (language={info.language})"
            )

        cached = self._callable_cache.get(info.path)
        if cached is not None:
            return cached

        fn = load_python_callable(info)            # expects CommandInfo
        self._callable_cache[info.path] = fn
        return fn

    # -------------------------
    # reload support
    # -------------------------

    def reload(self) -> None:
        reg, token_map = load_qx_registry(
            core_registry_path=self._core_registry_path,
            extension_registry_filename=self._extension_registry_filename,
            require_extension_registry=self._require_extension_registry,
        )
        self._registry = reg
        self._callable_cache.clear()

        # rebuild wrappers
        self._commands_by_name = {info.name: Command(info, self) for info in reg.commands}
        self._commands_by_token = {}

        for token, info in token_map.items():
            cmd = self._commands_by_name.get(info.name)
            if cmd is not None:
                self._commands_by_token[token] = cmd


def load_command_registry(
    *,
    core_registry_path: Optional[str | Path] = None,
    extension_registry_filename: str = DEFAULT_EXTENSION_REGISTRY_FILENAME,
    require_extension_registry: bool = True,
) -> CommandRegistry:
    reg, token_map = load_qx_registry(
        core_registry_path=core_registry_path,
        extension_registry_filename=extension_registry_filename,
        require_extension_registry=require_extension_registry,
    )
    return CommandRegistry(
        reg,
        token_map,
        core_registry_path=Path(core_registry_path).resolve() if core_registry_path is not None else None,
        extension_registry_filename=extension_registry_filename,
        require_extension_registry=require_extension_registry,
    )


_registry: Optional[CommandRegistry] = None


class _RegistryProxy:
    def _real(self) -> CommandRegistry:
        global _registry
        if _registry is None:
            _registry = load_command_registry()
        return _registry

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real(), name)

    def reload(self) -> None:
        global _registry
        if _registry is None:
            _registry = load_command_registry()
        else:
            _registry.reload()


qx_commands = _RegistryProxy()
