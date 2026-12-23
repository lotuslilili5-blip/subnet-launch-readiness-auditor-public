"""Which code of a repository is written for bittensor 11 already.

The adapter gives a file bittensor 10's client. In a program that was moved to 11, such a file
would hand it to code that uses it as 11's. One file alone seldom shows what it is written for,
so the files that import each other are judged together: by what most of them use, then by what
the files with the same requirements use, and by those requirements only where no code tells.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from .deps import DependencyPin, Services, generation

if TYPE_CHECKING:
    from .scan import SourceScan

AROUND = "the code around it is written for bittensor 11 already: {file} uses {name} (line {line})"
ASKED = "{file} asks for {pin}, and no code here is written for bittensor 10"

EITHER = frozenset({"B-WALLET", "B-SIGNATURE", "U-DYNAMIC"})  # what is found in code for 11 as well


class Programs:
    """Judges groups of files by the scans of all files, and by the requirements on bittensor."""

    def __init__(
        self, scans: Mapping[str, SourceScan], services: Services, pins: Iterable[DependencyPin]
    ) -> None:
        self.scans = scans
        self.services = services
        self.pins = tuple(pins)
        self.votes = {path: vote for path, scan in scans.items() if (vote := _written_for(scan)) is not None}
        self.near: dict[tuple[str, ...], list[str]] = defaultdict(list)  # the voters, by their requirements
        for path in sorted(self.votes):
            self.near[services.of(path)].append(path)

    @property
    def mixed(self) -> bool:
        """Whether anything speaks for 11; otherwise no program has to be looked at."""
        return 11 in self.votes.values() or any(generation(pin.spec) == 11 for pin in self.pins)

    def why_11(self, program: Iterable[str]) -> str:
        """Why the files of a program are taken for written for 11; "" when they are not."""
        files = sorted(program)
        services = {self.services.of(path) for path in files}
        pins = [pin for pin in self.pins if any(pin.path in service for service in services)]
        own = [path for path in files if path in self.votes]
        near = [path for service in sorted(services) for path in self.near.get(service, ())]
        lead = self._lead(own) or self._lead(near)
        if lead < 0 or not lead and not (pins and all(generation(pin.spec) == 11 for pin in pins)):
            return ""
        for path in (*own, *near):
            if self.votes[path] == 11:
                name, line = min(self.scans[path].newer.items(), key=lambda item: item[1])
                return AROUND.format(file=path, name=name, line=line)
        return ASKED.format(file=pins[0].path, pin=pins[0].raw)

    def all_for_11(self, paths: Iterable[str]) -> bool:
        """Whether all of ``paths`` belong to code written for 11. Judged by the requirements they share
        with other files, not by who imports whom: for a scan, which has not read that."""
        services = {self.services.of(path): path for path in paths}
        return self.mixed and all(
            self.why_11([path, *(near for near in self.near.get(service, ()) if near != path)])
            for service, path in services.items()
        )

    def _lead(self, voters: list[str]) -> int:
        """By how many files the code for 11 is ahead of the code for 10."""
        return sum(1 if self.votes[path] == 11 else -1 for path in voters)


def _written_for(scan: SourceScan) -> int | None:
    """11 or 10, or None for a file that would do under both."""
    if scan.adapter is not None:
        return 10  # and what it uses of 11, it uses through the adapter
    if scan.newer:
        return 11
    return 10 if any(finding.rule not in EITHER for finding in scan.findings) else None
