# ytmovie

Téléchargeur YouTube en ligne de commande, interactif et multiplateforme (Windows, Linux, Xubuntu). Il produit des fichiers **MP4 en H.264 + AAC**, lisibles presque partout, avec choix de la résolution, de la langue audio et des sous-titres convertis en **SRT**.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![yt-dlp](https://img.shields.io/badge/yt--dlp-g%C3%A9r%C3%A9%20dans%20.venv-111111)
![FFmpeg](https://img.shields.io/badge/FFmpeg-requis-007808)
![Plateformes](https://img.shields.io/badge/Windows%20%7C%20Linux%20%7C%20Xubuntu-2ea44f)
![Licence](https://img.shields.io/badge/Licence-usage%20personnel-lightgrey)

## Sommaire

- [Démarrage rapide](#démarrage-rapide)
- [Fonctionnalités](#fonctionnalités)
- [Prérequis](#prérequis)
- [Installation](#installation)
- [Utilisation](#utilisation)
- [Exemple de session](#exemple-de-session)
- [Configuration](#configuration)
- [Fonctionnement](#fonctionnement)
- [Structure du projet](#structure-du-projet)
- [Mise à jour](#mise-à-jour)
- [Dépannage](#dépannage)
- [Utilisation responsable](#utilisation-responsable)

## Démarrage rapide

**Linux / Xubuntu**

```bash
sudo apt update && sudo apt install -y python3 python3-venv ffmpeg
cd ytmovie_multiplatform
./ytmovie.sh
```

**Windows (PowerShell)**

```powershell
cd ytmovie_multiplatform
py .\ytmovie.py
```

Au premier lancement, le programme crée `.venv` et y installe `yt-dlp` tout seul. Aucune installation manuelle de dépendance Python n'est nécessaire.

## Fonctionnalités

- Résolution maximale au choix : 360p, 480p, 720p, 1080p, 1440p ou 2160p.
- Détection des langues audio annoncées par YouTube, français proposé en premier.
- Sous-titres : aucun, manuels, automatiques, ou les deux, dans une ou plusieurs langues.
- Conversion des sous-titres en SRT avec FFmpeg.
- Priorité à MP4 + H.264 + AAC, avec replis successifs si ce format n'existe pas.
- Détection automatique du moteur JavaScript (Node.js, Deno, Bun, QuickJS).
- Options `--cookies-from-browser` et `--cookies` pour contourner la vérification anti-robot.
- Une seule vidéo à la fois, même si l'URL appartient à une playlist (`--no-playlist`).
- Nouvelles tentatives automatiques en cas d'erreur réseau.
- Noms de fichiers compatibles Windows.
- Environnement virtuel `.venv` créé et réparé automatiquement.
- Lanceur `ytmovie.sh` qui vérifie Python, `venv` et FFmpeg avant de démarrer.

## Prérequis

| Outil | Version | Rôle |
|---|---|---|
| Python | 3.10 ou supérieur, avec le module `venv` | Exécute le programme |
| FFmpeg | toute version récente | Fusion audio/vidéo, conversion des sous-titres |
| Moteur JavaScript (Node.js, Deno, Bun ou QuickJS) | Node.js 20 ou supérieur recommandé | Permet à `yt-dlp` de déchiffrer les formats YouTube ; sans lui, certaines qualités sont absentes |
| Connexion Internet | | Téléchargement et installation de `yt-dlp` |

`yt-dlp` n'est pas à installer : il est géré dans `.venv`. `pipx` n'est pas nécessaire. Le programme détecte automatiquement `deno`, `node`, `bun` ou `quickjs` dans le `PATH` et affiche un avertissement si aucun n'est trouvé.

### Installer Python et FFmpeg

**Xubuntu / Ubuntu / Debian**

```bash
sudo apt update
sudo apt install python3 python3-venv ffmpeg nodejs
```

Node.js peut aussi venir de nvm ou de Deno : seule compte sa présence dans le `PATH` du terminal qui lance le programme.

**Windows**

1. Installer Python 3.10 ou supérieur depuis python.org, en cochant l'option « Add Python to PATH ».
2. Installer FFmpeg (par exemple `winget install Gyan.FFmpeg`) ou télécharger une distribution et ajouter son dossier `bin` au `PATH`.
3. Installer Node.js (par exemple `winget install OpenJS.NodeJS.LTS`).
4. Ouvrir un **nouveau** PowerShell et vérifier :

```powershell
py --version
ffmpeg -version
node --version
```

## Installation

1. Extraire l'archive, par exemple dans `~/ytmovie_multiplatform` ou `C:\Tools\ytmovie`.
2. Sous Linux, rendre le lanceur exécutable si nécessaire :

```bash
chmod +x ytmovie.sh
```

3. Lancer le programme (voir ci-dessous). Le premier démarrage est plus long, car `.venv` est créé et `yt-dlp` téléchargé.

### Lancer depuis n'importe quel dossier (facultatif)

Le lanceur retrouve son dossier même s'il est appelé par un lien symbolique ou un alias.

```bash
# Lien symbolique
mkdir -p ~/.local/bin
ln -s "$PWD/ytmovie.sh" ~/.local/bin/ytmovie

# Ou alias (bash : ~/.bashrc, zsh : ~/.zshrc)
alias ytmovie="$HOME/ytmovie_multiplatform/ytmovie.sh"
```

## Utilisation

### Lanceur bash / zsh (Linux, Xubuntu, macOS)

```bash
./ytmovie.sh                          # mode interactif, l'URL est demandée
./ytmovie.sh "https://youtu.be/XXXX"  # URL passée directement
./ytmovie.sh "URL" -o ~/Videos/Cours  # dossier de destination personnalisé
./ytmovie.sh "URL" --cookies-from-browser firefox   # cookies du navigateur (voir Dépannage)
./ytmovie.sh "URL" --cookies cookies.txt            # fichier de cookies Netscape
./ytmovie.sh --update                 # met à jour yt-dlp
./ytmovie.sh --reset                  # supprime .venv (recréé au prochain lancement)
./ytmovie.sh --help                   # aide
```

Le script est écrit en bash et fonctionne aussi depuis zsh : `./ytmovie.sh` utilise la ligne `#!/usr/bin/env bash`, quel que soit le shell de la session.

### Python directement (toutes plateformes)

```bash
python3 ytmovie.py [URL] [-o DOSSIER] [--cookies-from-browser NAVIGATEUR | --cookies FICHIER]   # Linux
py ytmovie.py [URL] [-o DOSSIER] [--cookies-from-browser NAVIGATEUR | --cookies FICHIER]        # Windows
```

### Étapes interactives

1. Coller l'URL de la vidéo (ignoré si elle est passée en argument).
2. Choisir la résolution maximale (480p par défaut).
3. Choisir la langue audio, si YouTube en annonce plusieurs.
4. Choisir le type de sous-titres puis leurs langues.
5. Confirmer le téléchargement.

`Entrée` valide le choix par défaut. Pour les listes de langues : numéros séparés par des virgules (`1,3`), `A` pour toutes, `N` ou `Entrée` pour aucune.

## Exemple de session

```text
==========================================================
 YouTube Downloader — MP4 compatible
==========================================================

Analyse de la vidéo et des langues…

Titre : Exemple de vidéo

Résolution maximale
  1. 360
  2. 480 (défaut)
  3. 720
  4. 1080
  5. 1440
  6. 2160
Choix : 3

Type de sous-titres
  1. Aucun
  2. Manuels (défaut)
  3. Automatiques
  4. Manuels et automatiques
Choix : 2

Sous-titres manuels
  1. fr
  2. en
  A. Toutes
  N. Aucune
Sélection (ex. 1,2 / A / N) : 1

Destination : /home/utilisateur/Videos/YouTube
Lancer le téléchargement ? [O/n] :
```

Les fichiers sont nommés `Titre de la vidéo [ID].mp4`, et les sous-titres SRT sont enregistrés à côté.

## Configuration

### Dossier de destination

Ordre de priorité :

1. l'option `-o` / `--output` ;
2. la variable d'environnement `YTMOVIE_DIR` ;
3. le dossier par défaut du système :

| Système | Dossier par défaut |
|---|---|
| Windows | `%USERPROFILE%\Downloads\Video` |
| Linux avec `/mnt/ext0` monté et accessible en écriture | `/mnt/ext0/Movies` |
| Autre Linux | `~/Videos/YouTube` |

```bash
export YTMOVIE_DIR="$HOME/Videos/Cours"   # bash / zsh
$env:YTMOVIE_DIR = "D:\Videos"            # PowerShell
```

Si `/mnt/ext0` existe mais n'est pas accessible en écriture, le programme se rabat sur `~/Videos/YouTube`.

## Fonctionnement

1. `ytmovie.sh` (facultatif) contrôle Python, `venv` et FFmpeg, puis lance `ytmovie.py`.
2. `ytmovie.py` crée `.venv` s'il n'existe pas et y installe `requirements.txt`.
3. Il se relance avec le Python de `.venv`.
4. Il interroge YouTube pour lister formats, langues et sous-titres.
5. Après vos choix, il appelle `yt-dlp` avec ce sélecteur de formats, du plus au moins souhaité :
   1. vidéo MP4/H.264 + audio de la langue choisie en M4A/AAC ;
   2. vidéo MP4/H.264 + audio M4A/AAC ;
   3. vidéo MP4/H.264 + meilleur audio ;
   4. vidéo H.264 + meilleur audio ;
   5. fichier unique MP4/H.264 ;
   6. replis sans contrainte de codec (meilleure vidéo + meilleur audio, ou meilleur fichier unique), toujours dans la limite de résolution choisie.
6. FFmpeg fusionne les pistes en MP4 et convertit les sous-titres en SRT.

## Structure du projet

```text
ytmovie_multiplatform/
├── ytmovie.py        # Programme principal
├── ytmovie.sh        # Lanceur bash/zsh avec vérifications
├── requirements.txt  # Dépendances Python (yt-dlp, curl_cffi)
├── README.md         # Documentation
├── .gitignore        # Exclut .venv et les fichiers temporaires
└── .venv/            # Créé automatiquement, à ne pas partager
```

## Mise à jour

YouTube change régulièrement : garder `yt-dlp` à jour règle la plupart des erreurs de téléchargement.

```bash
./ytmovie.sh --update                                      # Linux
.\.venv\Scripts\python.exe -m pip install --upgrade yt-dlp # Windows
```

Pour repartir d'un environnement propre : `./ytmovie.sh --reset` (ou supprimer le dossier `.venv`), puis relancer.

## Dépannage

**`FFmpeg est requis` / `FFmpeg est introuvable`**
FFmpeg n'est pas installé ou n'est pas dans le `PATH`. Voir [Installer Python et FFmpeg](#installer-python-et-ffmpeg). Sous Windows, rouvrir PowerShell après modification du `PATH`.

**Erreur à la création de `.venv`**
Le module `venv` manque. Sous Xubuntu / Ubuntu : `sudo apt install python3-venv`. Si une création précédente a échoué à moitié, exécuter `./ytmovie.sh --reset`.

**Installation de `yt-dlp` impossible**
Vérifier la connexion Internet, puis `./ytmovie.sh --reset` et relancer.

**`Permission denied` en lançant `./ytmovie.sh`**
Le bit d'exécution a été perdu à l'extraction : `chmod +x ytmovie.sh`. Alternative : `bash ytmovie.sh`.

**Destination inaccessible (par exemple `/mnt/ext0/Movies`)**
Vérifier que le volume est monté et accessible en écriture :

```bash
ls -ld /mnt/ext0
touch /mnt/ext0/Movies/test-write && rm /mnt/ext0/Movies/test-write
```

Sinon, choisir un autre dossier avec `-o` ou `YTMOVIE_DIR`.

**`Sign in to confirm you're not a bot`**
YouTube demande de prouver que la requête vient d'un humain. Dans l'ordre :

1. mettre `yt-dlp` à jour : `./ytmovie.sh --update` ;
2. passer les cookies d'un navigateur où vous êtes connecté à YouTube :

```bash
./ytmovie.sh "URL" --cookies-from-browser firefox
```

   Navigateurs reconnus : `firefox`, `chrome`, `chromium`, `brave`, `edge`, `opera`, `vivaldi`, `safari`, `whale`. Alternative : exporter un fichier `cookies.txt` et utiliser `--cookies cookies.txt` ;
3. changer de réseau ou réessayer plus tard.

Les cookies donnent accès à votre session YouTube : ne partagez jamais `cookies.txt` et ne l'ajoutez pas à Git (il est déjà dans `.gitignore`).

**`No supported JavaScript runtime could be found` ou résolution plus basse que demandée**
Aucun moteur JavaScript n'est accessible. Installez Node.js ou Deno, puis vérifiez que `node --version` (ou `deno --version`) fonctionne dans le terminal qui lance le programme. Avec nvm, le `PATH` doit être chargé dans ce terminal.

**`no impersonate target is available`**
Avertissement sans gravité. `curl_cffi` le supprime ; il est installé avec `./ytmovie.sh --update`.

**Autres erreurs YouTube (HTTP 403, signature)**
Mettre d'abord `yt-dlp` à jour (`./ytmovie.sh --update`), puis vérifier le moteur JavaScript ci-dessus.

**Une résolution ou une langue n'est pas proposée**
YouTube ne fournit pas toujours toutes les pistes pour chaque vidéo. Le programme applique alors le repli le plus proche. Les métadonnées de langue peuvent aussi être absentes ou inexactes.

**Le MP4 ne se lit pas sur un ancien lecteur**
Les codecs H.264 et AAC sont privilégiés, mais pas garantis si YouTube ne les propose pas pour la vidéo. L'extension `.mp4` seule ne garantit pas la compatibilité.

## Utilisation responsable

Ne télécharger que des contenus que vous avez le droit de télécharger. Respectez le droit d'auteur, les conditions d'utilisation de YouTube et la législation de votre pays.

---

Construit sur [yt-dlp](https://github.com/yt-dlp/yt-dlp) et [FFmpeg](https://ffmpeg.org/).
