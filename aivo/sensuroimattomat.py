"""A1132 (29.11.2026): sensuroimattomia malleja ei yhdisteta qweniin, maverickiin eika muihin malleihin samassa
vastauksessa (yhdistelmat, itsetarkistus). Ne saavat olla vain keskenaan. Mallien pitaa olla myos sallittujen listalla
(openrouter_zdr.AVOIMET_MALLIT, testi test_openrouter_zdr.SensuroimattomatTesti). Ei verkkokutsuja eika tuonteja."""
from __future__ import annotations

from typing import Any, Iterable

SENSUROIMATTOMAT: frozenset[str] = frozenset({
    "cognitivecomputations/dolphin-mistral-24b-venice-edition",
    "nousresearch/hermes-4-405b",
})


def sekoittaa(mallit: Iterable[Any]) -> bool:
    """Tosi, jos joukossa on seka sensuroimaton etta muu malli. Tyhjat ja None ohitetaan."""
    joukko = {m for m in mallit if m}
    return bool(joukko & SENSUROIMATTOMAT) and bool(joukko - SENSUROIMATTOMAT)
