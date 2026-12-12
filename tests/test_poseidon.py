from __future__ import annotations

import base64
import hashlib
import json
import unittest
from unittest.mock import patch

from debrid_pelis.web.poseidon import (
    PoseidonHD,
    _rot13,
    decode_voe_config,
    solve_altcha,
)


def encode_voe_config(config: dict) -> str:
    first = base64.b64encode(
        json.dumps(config, separators=(",", ":")).encode()
    ).decode()
    shifted = "".join(chr(ord(char) + 3) for char in first[::-1])
    second = base64.b64encode(shifted.encode("latin-1")).decode()
    second = second[:1] + "@$" + second[1:]
    return _rot13(second)


class PoseidonTest(unittest.TestCase):
    def test_voe_config_roundtrip(self):
        config = {
            "source": "https://cdn.example/master.m3u8",
            "direct_access_url": "https://cdn.example/video.mp4",
            "title": "Prueba",
        }
        self.assertEqual(decode_voe_config(encode_voe_config(config)), config)

    def test_altcha_pbkdf2_solver(self):
        nonce = bytes.fromhex("00112233")
        salt = bytes.fromhex("aabbccdd")
        challenge = {
            "parameters": {
                "algorithm": "PBKDF2/SHA-256",
                "cost": 10,
                "keyLength": 16,
                "keyPrefix": "0",
                "nonce": nonce.hex(),
                "salt": salt.hex(),
            },
            "signature": "00",
        }
        counter, derived = solve_altcha(challenge)
        self.assertTrue(derived.startswith("0"))
        expected = hashlib.pbkdf2_hmac(
            "sha256",
            nonce + counter.to_bytes(4, "big"),
            salt,
            10,
            dklen=16,
        ).hex()
        self.assertEqual(derived, expected)

    def test_online_sources_supports_voe_vidara_and_doodstream(self):
        movie = {
            "titles": {"name": "Prueba"},
            "releaseDate": "2020-05-01",
            "videos": {
                "spanish": [
                    {"cyberlocker": "voesx", "result": "w1"},
                    {"cyberlocker": "vidara", "result": "w2"},
                    {"cyberlocker": "doodstream", "result": "w3"},
                    {"cyberlocker": "streamwish", "result": "w4"},
                ]
            },
        }
        client = PoseidonHD()
        targets = {
            "w1": "https://voe.sx/e/abcd",
            "w2": "https://vidara.to/e/defg",
            "w3": "https://playmogo.com/e/ghij",
            "w4": "https://streamwish.to/e/jklm",
        }
        with (
            patch.object(
                client,
                "_find_movie",
                return_value=("https://www.poseidonhd2.co/pelicula/1/prueba", movie),
            ),
            patch.object(
                client,
                "_player_target",
                side_effect=lambda wrapper, _referer: targets[wrapper],
            ),
            patch.object(
                client,
                "_voe_playback",
                return_value={"url": "https://voe.example/master.m3u8"},
            ),
            patch.object(
                client,
                "_probe_online",
                return_value=("720p", 2),
            ),
            patch("debrid_pelis.web.poseidon._seriesgod") as seriesgod,
            patch(
                "debrid_pelis.web.poseidon._doodstream_source",
                return_value=(
                    "https://dood.example/video.mp4",
                    "MP4",
                    {"Referer": "https://playmogo.com/"},
                ),
            ),
        ):
            seriesgod.resolve_vidara_filecode.return_value = {
                "streaming_url": "https://vidara.example/master.m3u8"
            }
            sources = client.online_sources("Prueba", "2020", 1)

        self.assertEqual(len(sources), 3)
        self.assertEqual(
            {source["provider"] for source in sources},
            {"Voe", "Vidara", "Doodstream"},
        )
        self.assertTrue(all(source["direct"] for source in sources))
        self.assertTrue(all(source["language_label"] == "ESP" for source in sources))


if __name__ == "__main__":
    unittest.main()
