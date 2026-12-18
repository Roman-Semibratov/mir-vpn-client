# vendor\ — ядро VPN (в git не коммитится)

Сюда перед сборкой положите два файла (они игнорируются `.gitignore`):

| Файл | Откуда |
|---|---|
| `mihomo.exe` | релизы [MetaCubeX/mihomo](https://github.com/MetaCubeX/mihomo/releases), `mihomo-windows-amd64.exe` → переименовать |
| `wintun.dll` | [wintun.net](https://www.wintun.net/) (архив `wintun-x64.zip`) |

Эти компоненты распространяются по своим лицензиям (mihomo — GPL-3.0),
поэтому в публичный репозиторий исходников не входят.
