# YTMovie

Téléchargeur **YouTube et Facebook** multiplateforme (Windows, Linux, Xubuntu) avec deux interfaces qui partagent le même code de téléchargement :

- une **application web Django** : on colle une URL, la vidéo est analysée, on choisit résolution, format, langue audio et sous-titres, on confirme, puis on suit la progression réelle ;
- une **ligne de commande** (`core/ytmovie.sh`, ou `python manage.py ytmovie`) qui offre les mêmes fonctions, avec le même code et la même configuration.

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.1-0C4B33?logo=django&logoColor=white)
![yt-dlp](https://img.shields.io/badge/yt--dlp-extract__info-111111)
![FFmpeg](https://img.shields.io/badge/FFmpeg-requis-007808)

## Sommaire

- [Démarrage rapide](#démarrage-rapide)
- [Prérequis système](#prérequis-système)
- [Installation](#installation)
- [Configuration (.env)](#configuration-env)
- [Lancer l'application](#lancer-lapplication)
- [Utilisation de l'interface web](#utilisation-de-linterface-web)
- [Navigation et affichage selon l'écran](#navigation-et-affichage-selon-lécran)
- [Liste d'attente](#liste-dattente)
- [Comptes et authentification](#comptes-et-authentification)
- [Architecture](#architecture)
- [API JSON](#api-json)
- [Sécurité](#sécurité)
- [Plateformes prises en charge](#plateformes-prises-en-charge)
- [Cookies YouTube et Facebook](#cookies-youtube-et-facebook)
- [Performances](#performances)
- [Tests](#tests)
- [Ligne de commande (CLI)](#ligne-de-commande-cli)
- [Mise à jour](#mise-à-jour)
- [Dépannage](#dépannage)
- [Utilisation responsable](#utilisation-responsable)

## Démarrage rapide

**Linux / Xubuntu**

```bash
sudo apt update && sudo apt install -y python3 python3-venv ffmpeg nodejs
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # puis renseigner DJANGO_SECRET_KEY
python manage.py migrate
python manage.py runserver
```

**Windows (PowerShell)**

```powershell
winget install Gyan.FFmpeg OpenJS.NodeJS.LTS      # puis ouvrir un nouveau PowerShell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env                            # puis renseigner DJANGO_SECRET_KEY
py manage.py migrate
py manage.py runserver
```

Créer un compte administrateur (`python manage.py createsuperuser`, utile pour la page Cookies), puis ouvrir <http://127.0.0.1:8000/> : la page de connexion propose aussi **Créer un compte** ([détails](#comptes-et-authentification)).

## Prérequis système

| Outil | Version | Rôle |
|---|---|---|
| Python | 3.12 ou supérieur (exigé par Django 6.1) | Exécute l'application et la CLI |
| FFmpeg | toute version récente | Fusion audio/vidéo, conversion des sous-titres en SRT |
| Node.js ou Deno (Bun, QuickJS acceptés) | Node.js 20+ recommandé | Permet à yt-dlp de déchiffrer les formats YouTube ; sans lui, des qualités manquent |
| Connexion Internet | | Accès à YouTube et à Facebook |
| curl_cffi (déjà dans `requirements.txt`) | | Facebook l'exige pour certaines vidéos quand des cookies connectés sont utilisés |

FFmpeg et le moteur JavaScript sont des logiciels externes : ils ne sont **pas** dans `requirements.txt`. L'application les détecte, affiche leur état sous le champ d'URL, et `python manage.py check` signale ce qui manque. Sans FFmpeg, les téléchargements sont refusés avec un message explicite.

## Installation

1. Extraire l'archive et ouvrir un terminal dans le dossier du projet.
2. Créer et activer un environnement virtuel (voir [Démarrage rapide](#démarrage-rapide)).
3. Installer les dépendances : `pip install -r requirements.txt`.
4. Créer le fichier de configuration : copier `.env.example` vers `.env` (voir ci-dessous).
5. Créer la base de données locale : `python manage.py migrate`.

## Configuration (.env)

Tous les paramètres sensibles ou propres à la machine sont dans `.env` (ignoré par Git). `.env.example` en donne le modèle, sans aucune donnée sensible. Les variables déjà définies dans l'environnement du système restent prioritaires.

| Variable | Rôle | Défaut |
|---|---|---|
| `DJANGO_SECRET_KEY` | Clé secrète Django. Obligatoire quand `DJANGO_DEBUG=False`. | aucune |
| `DJANGO_DEBUG` | `True` en développement local, `False` sinon | `False` |
| `DJANGO_ALLOWED_HOSTS` | Hôtes autorisés, séparés par des virgules | `localhost,127.0.0.1,[::1]` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Origines autorisées pour les POST derrière un proxy ou en HTTPS | vide |
| `YTMOVIE_DIR` | Dossier des vidéos et sous-titres (un chemin relatif part de la racine du projet) | dossier système, voir ci-dessous |
| `YTMOVIE_COOKIES_FILE` | Fichier `cookies.txt` (format Netscape) pour la vérification anti-robot. Voir [Cookies YouTube et Facebook](#cookies-youtube-et-facebook). | vide |
| `YTMOVIE_COOKIES_FROM_BROWSER` | Navigateur dont lire les cookies (`firefox`, `chrome`, `brave`, `edge`...). Incompatible avec `YTMOVIE_COOKIES_FILE`. | vide |
| `YTMOVIE_MAX_CONCURRENT_DOWNLOADS` | Téléchargements simultanés autorisés | `2` |
| `YTMOVIE_MODE` | `auto`, `local` ou `remote` : le serveur tourne-t-il sur votre machine ? (détection des navigateurs) | `auto` |
| `YTMOVIE_FRAGMENT_THREADS` | Fragments HLS/DASH téléchargés en parallèle par téléchargement (1 à 16). Voir [Performances](#performances). | `auto` (4 avec 2 téléchargements simultanés) |
| `YTMOVIE_FFMPEG_THREADS` | Fils FFmpeg d'une conversion H.264 (1 à 16) | `auto` (cœurs ÷ tâches actives, 8 au plus) |
| `YTMOVIE_X264_PRESET` | Réglage de l'encodeur x264 pour la conversion (`ultrafast` à `veryslow`) | `auto` (`veryfast`) |
| `YTMOVIE_REUSE_ANALYSIS` | Le téléchargement réutilise l'analyse faite quelques minutes plus tôt au lieu d'interroger de nouveau le site | `True` |
| `YTMOVIE_DATA_DIR` | Dossier privé du serveur : cookies importés (chiffrés) et clé. Ne jamais le versionner. | `data/` |
| `YTMOVIE_COOKIES_KEY` | Clé de chiffrement des cookies importés (32 octets en base64 URL-safe). Sans elle, `data/cookies.key` est créé. | vide |
| `YTMOVIE_COOKIES_MAX_BYTES` | Taille maximale d'un fichier de cookies importé | `524288` |
| `YTMOVIE_AGENT_TOKEN_DAYS` | Durée de validité d'un jeton d'import (extension, agent) | `30` |
| `YTMOVIE_ALLOW_INSECURE_COOKIES` | Autorise l'import de cookies en HTTP non chiffré hors localhost (réseau de confiance uniquement) | `False` |
| `DJANGO_ADMIN_URL` | Chemin de l'administration ([détails](#adresse-de-ladministration)) | `coulisses-7f3k9q/` |
| `YTMOVIE_ALLOW_SIGNUP` | `False` ferme l'inscription (les comptes se créent alors avec `createsuperuser` ou dans l'administration) | `True` |
| `DJANGO_SECURE_COOKIES` | `True` derrière HTTPS : cookies de session et CSRF marqués `Secure` (sinon la connexion échouerait en HTTP) | `False` |
| `YTMOVIE_LOGIN_MAX_ATTEMPTS` · `YTMOVIE_LOGIN_LOCK_MINUTES` | Échecs de connexion tolérés par identifiant et adresse, puis durée du blocage | `5` · `15` |
| `YTMOVIE_SIGNUP_MAX_PER_HOUR` · `YTMOVIE_RESET_MAX_PER_HOUR` | Inscriptions, et demandes de réinitialisation, par adresse et par heure | `10` · `5` |
| `YTMOVIE_EMAIL_HOST` · `YTMOVIE_EMAIL_PORT` · `YTMOVIE_EMAIL_TLS` · `YTMOVIE_EMAIL_USER` · `YTMOVIE_EMAIL_PASSWORD` · `YTMOVIE_EMAIL_FROM` | Envoi SMTP des liens de réinitialisation. Sans `YTMOVIE_EMAIL_HOST`, le message s'affiche dans la console du serveur. | console · `587` · `True` · vide · vide · `YTMovie <webmaster@localhost>` |

Générer une clé secrète :

```bash
python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

Dossier de téléchargement par défaut (même règle que la CLI) :

| Système | Dossier |
|---|---|
| Windows | `%USERPROFILE%\Downloads\Video` |
| Linux avec `/mnt/ext0` monté et accessible en écriture | `/mnt/ext0/Movies` |
| Autre Linux | `~/Videos/YouTube` |

Les cookies donnent accès à votre session YouTube : ils ne sont jamais affichés dans l'interface, ni renvoyés par l'API, ni inclus dans les messages d'erreur.

## Lancer l'application

```bash
python manage.py runserver                  # local : http://127.0.0.1:8000/
python manage.py runserver 0.0.0.0:8000     # réseau local (ajouter l'adresse du serveur à DJANGO_ALLOWED_HOSTS)
```

`python manage.py check` vérifie la configuration et les prérequis (FFmpeg, moteur JavaScript, dossier de destination, cookies).

Les fichiers statiques de Django (administration seulement) sont servis par WhiteNoise, y compris avec `DJANGO_DEBUG=False`. En production, lancer `python manage.py collectstatic --noinput` à chaque mise à jour.

**Un seul processus serveur.** Les téléchargements s'exécutent dans des threads du serveur ; la progression est enregistrée en base, donc rechargement de page et fermeture d'onglet sont sans effet. Si le serveur est arrêté pendant un téléchargement, celui-ci est marqué « interrompu » au redémarrage et peut être relancé (les fichiers partiels `.part` sont réutilisés). Pour un déploiement durable, utiliser un seul worker avec plusieurs threads (par exemple `gunicorn --workers 1 --threads 8 config.wsgi`).

## Utilisation de l'interface web

1. **URL.** Coller l'adresse d'une vidéo YouTube ou Facebook (voir [Plateformes prises en charge](#plateformes-prises-en-charge)) : le site est reconnu automatiquement (« Facebook détecté » s'affiche sous le champ). L'URL est validée côté serveur ; playlists, chaînes, pages, profils et directs sont refusés avec un message précis.
2. **Analyse.** Un indicateur de chargement s'affiche pendant la lecture des métadonnées par yt-dlp (`extract_info`, sans téléchargement). Sont présentés : miniature, titre, durée, chaîne, date, codecs, langues audio et sous-titres.
3. **Choix.** Seules les options réellement disponibles sont proposées :
   - **Format et codec** : MP4 (H.264 + AAC), WebM (VP9 + Opus), MKV (AV1 + Opus) ou Automatique ; un codec absent de la vidéo n'apparaît pas.
   - **Résolution maximale** : liste des résolutions existantes pour le format choisi, avec une taille estimée. 480p par défaut, comme la CLI.
   - **Langue audio** : français présélectionné s'il existe, sinon piste par défaut de la plateforme (Facebook n'indique en général pas de langue audio).
   - **Sous-titres** : aucun, manuels, automatiques ou les deux, avec recherche et sélection par langue.
4. **Nom du fichier.** Le champ « Nom du fichier » propose le **titre original de la vidéo, sans identifiant** (caractères interdits retirés ; `Titre (2)` si un fichier porte déjà ce nom, pour ne jamais écraser une autre vidéo) ; il se modifie librement, l'extension (`.mp4`, `.mkv`, `.webm`) reste fixe et est ajoutée automatiquement. La longueur est limitée **en octets** selon le système de fichiers du serveur (255 sur ext4, 143 sur un dossier chiffré eCryptfs, moins une marge pour les fichiers temporaires de yt-dlp) : le compteur l'indique et la saisie est coupée à la limite. Avant la confirmation, le serveur renvoie le nom réellement retenu et signale tout ajustement (caractères interdits remplacés, extension retirée, nom raccourci) ; un nom déjà présent dans le dossier est refusé plutôt que d'écraser ou de réutiliser le fichier d'une autre vidéo.
5. **Confirmation.** Une fenêtre récapitule les choix et le dossier de destination ; rien ne démarre avant le clic sur « Confirmer le téléchargement ».
6. **Téléchargement.** Une barre animée affiche le pourcentage réel, le volume téléchargé (sur le total), la vitesse et le temps restant, avec trois étapes (préparation, téléchargement, finalisation). Quand le transfert est terminé, la **fusion de la vidéo et de l'audio** (ou l'extraction audio, la conversion) a son propre indicateur : couleur violette, anneau animé, durée écoulée, sans pourcentage inventé. Annulation possible, nouvelle tentative en cas d'échec réseau, lien vers chaque fichier terminé. Une même vidéo ne peut pas être lancée deux fois en parallèle.
7. **Historique.** Les téléchargements récents restent accessibles sous le formulaire et **se mettent à jour seuls** : chaque ligne indique l'état (en attente, téléchargement avec son pourcentage, fusion, terminé, annulé, échec) et sa progression, y compris pour les tâches qui ne sont pas ouvertes. Le suivi tient en une boucle : détail de la tâche ouverte chaque seconde, liste relue toutes les 2 s tant qu'une autre tâche est active (toutes les 10 s sinon, 15 s au repos), arrêt quand l'onglet est masqué, reprise immédiate à son retour, délais croissants (1, 2, 4, 8 s) si le serveur ne répond plus. Les réponses reçues dans le désordre sont écartées (numéro de requête), les lignes ne sont jamais reconstruites ni dupliquées, et rien n'est redessiné quand rien n'a changé.

**Erreurs.** Aucune erreur n'est masquée : chaque message d'erreur (yt-dlp, serveur, réseau, système de fichiers) s'affiche dans l'interface avec une phrase lisible et, repliés sous « Détails techniques », son code et le texte technique d'origine. Les messages d'erreur restent affichés jusqu'à leur fermeture. Un téléchargement terminé mais incomplet (par exemple des sous-titres refusés par YouTube, que yt-dlp ne traite que comme un avertissement) affiche un bandeau d'avertissement. Si l'échec vient du nom du fichier (`Errno 36`, nom refusé), un champ « Renommer et réessayer » apparaît.

Trois thèmes sont disponibles dans les paramètres : **Clair** (`light`), **Sombre** (`dracula`) et **Nord** (`synthwave`) (le choix est mémorisé ; sans choix, le thème suit le système). L'interface s'adapte aux écrans mobiles et respecte la préférence « réduire les animations ».

## Navigation et affichage selon l'écran

Toutes les pages partagent le même en-tête (`templates/downloader/_topbar.html`) : logo, navigation (Télécharger, Liste d'attente, Cookies) et choix du thème. La page courante est marquée (`aria-current="page"`). La mise en page s'adapte en trois paliers :

| Écran | Navigation | Thème |
|---|---|---|
| Petit (jusqu'à 720 px) | Barre d'onglets fixe en bas de l'écran, à portée du pouce : icônes seules ; le libellé apparaît pour l'onglet actif, au survol et au focus clavier | Sous-menu (bouton palette) dans l'en-tête |
| Moyen (721 à 1023 px) | Icônes et libellés dans l'en-tête | Sous-menu (bouton palette) |
| Grand (1024 px et plus) | Icônes et libellés dans l'en-tête | Boutons Dark / Light / Nord dépliés |

Le contenu s'élargit sur grand écran (70 rem à partir de 1280 px, 78 rem à partir de 1680 px). Les notifications et la barre de confirmation restent au-dessus de la barre d'onglets (variable CSS `--dock`). Les transitions (libellés, sous-menu, changement de page) sont courtes et désactivées par `prefers-reduced-motion`. Le sous-menu des thèmes se ferme avec `Échap`, un clic à l'extérieur ou le choix d'un thème. Le CSS est dans `static/downloader/css/app.css` (§3 en-tête, §18b paliers) ; `tests/test_navigation.py` vérifie que la structure est identique sur toutes les pages.

## Liste d'attente

La page **Liste d'attente** (menu en haut, `/waitlist/`) met des vidéos de côté pour les télécharger plus tard : **rien n'est téléchargé tant que vous ne le demandez pas**.

- **Ajouter.** Trois façons, avec le même formulaire d'options que la page Télécharger (nom, format et codec, résolution, langue audio, sous-titres). Sur la page Télécharger, après l'analyse et vos choix, **« Ajouter à la liste d'attente »** met la vidéo de côté avec ces choix. Sur la page Liste d'attente, collez une URL puis **« Choisir les options et ajouter »** : la vidéo est analysée, une fenêtre affiche le formulaire (préréglé comme sur la page Télécharger), et rien n'est enregistré avant « Ajouter à la liste ». **« Ajout rapide »** ajoute tout de suite avec les réglages par défaut (MP4 H.264, 480p, français en priorité, sous-titres français manuels s'il y en a). Une vidéo déjà présente est refusée avec un message (jamais de doublon) ; deux éléments ne peuvent pas viser le même nom de fichier (le nom proposé est alors décalé en « Titre (2) » à l'ajout rapide).
- **Modifier.** Chaque vidéo qui attend (ou qui est planifiée) a un bouton **« Modifier »** (crayon) : la même fenêtre s'ouvre, préremplie avec les réglages actuels, et « Enregistrer les modifications » les enregistre en base. Ils s'appliquent au téléchargement à venir : au lancement, la tâche est créée avec les réglages enregistrés, même si la vidéo était déjà planifiée. Les mêmes contrôles qu'à l'ajout s'appliquent (aucune option que la vidéo ne propose pas, nom valide et libre) ; une fois le téléchargement lancé, les réglages ne se modifient plus (`item_started`). L'analyse de la vidéo est conservée avec l'élément (`WaitingItem.analysis`) pour proposer les choix sans la refaire ; un élément ajouté avant cette fonction la relit une seule fois à sa première modification. Chaque compte ne modifie que ses propres éléments.
- **Informations affichées.** Miniature, titre, plateforme, chaîne, durée, date et vues, lien vers la vidéo, options retenues (format, résolution maximale, audio, sous-titres, taille estimée) et nom du fichier final.
- **Ordre.** L'ordre de la liste est l'ordre de téléchargement. Faites glisser une vidéo par sa poignée (souris ou doigt ; `Échap` annule), utilisez les flèches Monter/Descendre, ou le clavier sur la poignée (`↑`, `↓`, `Début`, `Fin`). L'ordre est enregistré tout de suite.
- **Lancer.** « Télécharger » démarre une vidéo ; « Lancer toute la liste » les *planifie* toutes : elles partent dans l'ordre de la liste, autant à la fois que `YTMOVIE_MAX_CONCURRENT_DOWNLOADS` le permet, les suivantes démarrant d'elles-mêmes dès qu'une place se libère, même onglet fermé. Le bouton individuel, quand toutes les places sont prises, planifie la vidéo au lieu d'échouer. « Arrêter la planification » remet les vidéos non démarrées en attente sans toucher aux téléchargements en cours.
- **Après le lancement.** Une vidéo lancée passe dans la section « Lancées » avec sa progression, son annulation, sa nouvelle tentative, ses fichiers et ses erreurs ; « Suivi détaillé » ouvre sa carte complète sur la page Télécharger. « Retirer les terminées » nettoie la liste.
- **Persistance.** La liste est enregistrée en base (`WaitingItem`) : elle survit à l'arrêt et au redémarrage du serveur. Seule la *planification* en cours vit en mémoire, comme les tâches en cours : après un redémarrage, les vidéos non démarrées restent dans la liste, et il suffit de relancer. Un lancement qui échoue (par exemple un fichier du même nom apparu entre-temps) affiche sa cause sur la vidéo concernée, sans bloquer les suivantes.

**Intégration.** Aucun second chemin de téléchargement : un élément lancé devient un `DownloadJob` ordinaire, créé par `runner.create_job_for` (la fonction dont `create_job` n'est plus que l'enveloppe), avec les mêmes contrôles (capacité, doublon, nom, FFmpeg). Les URL de flux ne sont pas conservées (elles expirent) : l'extraction est refaite au moment du téléchargement. Code : `services/waitlist.py` (logique et répartiteur), `waitlist_views.py`, `static/downloader/js/waitlist.js` et `waitlist-logic.js` (logique sans DOM, testée avec Node). Le formulaire d'options est partagé avec la page Télécharger : champs dans `templates/downloader/_options_fields.html`, comportement dans `static/downloader/js/options-form.js` (la logique de préremplissage, sans DOM, dans `options-logic.js`, testée avec Node).

## Adresse de l'administration

L'administration Django est servie par défaut à `/coulisses-7f3k9q/` ; `/admin/` répond 404. Cette valeur par défaut figure dans le code : choisissez la vôtre dans `.env`, puis redémarrez le serveur.

```
DJANGO_ADMIN_URL=votre-chemin-secret/
```

Les noms évidents (`admin`, `administrator`, `dashboard`) et les préfixes de l'application sont refusés. Masquer l'adresse ne remplace ni les mots de passe solides, ni les permissions, ni la protection CSRF, ni HTTPS. Les URL inexistantes affichent la page 404 de YTMovie, qui ne liste aucune route (même avec `DJANGO_DEBUG=True`). Les autres pages de débogage révèlent le code et les réglages : mettez `False` dès que le serveur est accessible à d'autres.

## Comptes et authentification

Toutes les pages et toutes les routes de l'API exigent un compte connecté (sauf l'import de cookies par jeton, qui a sa propre authentification). Un visiteur anonyme est renvoyé vers `/accounts/login/` (puis vers la page demandée), et l'API répond `401` en JSON (`auth_required`) ; le JavaScript ramène alors à la connexion.

- **Inscription** (`/accounts/signup/`) : identifiant, adresse e-mail (sert uniquement à réinitialiser le mot de passe) et mot de passe de 10 caractères au moins, refusé s'il est courant, entièrement numérique ou trop proche de l'identifiant. Identifiant et e-mail sont uniques sans tenir compte de la casse. Un compte inscrit n'a aucun droit d'administration. `YTMOVIE_ALLOW_SIGNUP=False` ferme l'inscription.
- **Connexion / déconnexion** : « Rester connecté » garde la session 14 jours, sinon elle se ferme avec le navigateur. La déconnexion se fait par `POST` (menu du compte en haut à droite) et détruit la session côté serveur. Après 5 échecs (par identifiant et adresse), la connexion est bloquée 15 minutes, même avec le bon mot de passe.
- **Mot de passe oublié** (`/accounts/password-reset/`) : un lien à usage unique, valable 2 heures, est envoyé par e-mail. La réponse est la même que l'adresse existe ou non. Changer le mot de passe ferme les autres sessions du compte. Sans `YTMOVIE_EMAIL_HOST`, le message (avec son lien) est écrit dans la console du serveur : pratique en local, à remplacer par un vrai SMTP si d'autres personnes utilisent l'outil.
- **Sessions** : cookies `ytmovie_session` et `ytmovie_csrf` (noms propres au projet : sur `localhost`, les cookies sont partagés entre tous les ports), `HttpOnly`, `SameSite=Lax`, identifiant de session renouvelé à la connexion, pages de compte sans cache. Derrière HTTPS, mettre `DJANGO_SECURE_COOKIES=True`. Un middleware refuse par défaut toute nouvelle page non marquée publique.
- **Isolation.** Chaque liste d'attente, analyse, téléchargement et fichier appartient à un compte (`owner`). Un compte ne voit, ne modifie, ne supprime et ne télécharge que ses données ; celles d'un autre compte répondent `404`, exactement comme une ressource inexistante (rien ne révèle qu'elles existent). Les rangs, doublons et limites de la liste sont propres à chaque compte, et la même vidéo peut figurer dans plusieurs listes. Le lancement automatique de la liste répartit les places libres entre les comptes (le premier de chaque liste passe avant le deuxième de n'importe laquelle). Seule la capacité du serveur (`YTMOVIE_MAX_CONCURRENT_DOWNLOADS`) est partagée.
- **Fichiers.** Chaque compte télécharge dans son propre sous-dossier de `YTMOVIE_DIR`, nommé d'après son nom d'utilisateur (avec un suffixe `-2`, `-3`… si ce nom est déjà pris ; le dossier ne change pas si le compte est renommé). Les anciens dossiers `u<id>/` restent lisibles ; `python manage.py migrate_user_folders` les déplace (simulation par défaut, `--apply` pour exécuter) : pas de conflit de noms entre comptes, et un message ne mentionne jamais le fichier de quelqu'un d'autre. La CLI écrit toujours directement dans `YTMOVIE_DIR`.
- **Persistance.** Les listes sont en base : elles survivent à la déconnexion, à la reconnexion et au redémarrage. Supprimer un compte supprime ses données (et celles-là seulement).
- **Page Cookies.** Les cookies sont ceux du serveur, partagés par tous les comptes : la page reste réservée aux administrateurs (permission `manage_cookies`) et son lien n'apparaît qu'à eux.

**Mise à jour depuis une version sans comptes.** `python manage.py migrate` ajoute le propriétaire. S'il n'y a qu'**un seul** compte, les téléchargements et la liste d'attente existants lui sont rattachés automatiquement ; sinon ils restent sans propriétaire (donc invisibles de tous) jusqu'à `python manage.py claim_legacy_data <identifiant>`. Les anciens fichiers, à la racine de `YTMOVIE_DIR`, restent téléchargeables par leur propriétaire.

Code : application `accounts/` (formulaires, vues, limitation d'essais, gabarits), `downloader/services/waitlist.py` et `files.py` (isolation), `config/settings.py` (sessions, e-mail, middleware).

## Développement : éditeur et vérification des types

Pyright (nvim, VS Code…) lit `pyrightconfig.json` et le `.venv` du projet. Pour qu'il connaisse les modèles et les vues de Django (`Model.objects`, type des champs, `request.user`), installez les stubs dans le même environnement : `pip install -r requirements-dev.txt`, puis relancez l'éditeur. Sans eux, Pyright signale des centaines de fausses erreurs sur du code qui fonctionne. `pyright` en ligne de commande, à la racine, doit afficher `0 errors`.

## Architecture

```text
ytmovie_multiplatform/
├── manage.py
├── requirements.txt
├── .env.example              # modèle de configuration (sans secret)
├── accounts/                 # comptes : inscription, connexion, réinitialisation, limitation d'essais
├── config/                   # réglages Django (lecture de .env), URLs, WSGI/ASGI
├── core/                     # logique partagée (sans Django ni yt-dlp)
│   ├── errors.py             # YTMovieError, FilenameError
│   ├── platforms.py          # registre des plateformes (hôtes, cookies, miniatures, options yt-dlp)
│   ├── formats.py            # profils de format (Profile abstraite), langues, sous-titres
│   ├── filenames.py          # règles de nommage, DestinationDirectory
│   ├── command.py            # options communes et DownloadCommand (arguments yt-dlp)
│   ├── tools.py              # FFmpeg, moteur JavaScript
│   ├── mediacheck.py         # vérification et conversion MP4 (H.264 + AAC)
│   ├── hardware.py           # cœurs et mémoire de la machine, réglages de performance qui en découlent
│   ├── console.py            # questions dans le terminal
│   ├── environment.py        # .venv (racine), dépendances, démarrage de Django
│   ├── ytmovie.py            # lanceur de la CLI (Windows, Linux, macOS)
│   ├── ytmovie.sh            # lanceur bash : trouve Python 3.12+ puis appelle ytmovie.py
│   └── test_*.py             # non-régression de core/
└── downloader/               # application Django
    ├── validators.py         # validation des URL : détection de la plateforme, un analyseur par site
    ├── errors.py             # erreurs classées, messages nettoyés des secrets
    ├── models.py             # VideoAnalysis (analyse), DownloadJob (téléchargement), WaitingItem (liste d'attente)
    ├── views.py, urls.py     # page, API JSON, accès aux fichiers
    ├── waitlist_views.py     # page et API de la liste d'attente
    ├── checks.py             # vérifications `manage.py check`
    ├── services/
    │   ├── ytdlp.py          # passerelle yt-dlp (options, journal silencieux)
    │   ├── analysis.py       # extract_info et description des options disponibles
    │   ├── info_cache.py     # mémoire courte des analyses, réutilisées par le téléchargement
    │   ├── options.py        # validation du choix de l'utilisateur
    │   ├── runner.py         # téléchargements en arrière-plan, progression, annulation
    │   ├── waitlist.py       # liste d'attente : ajout, modification, ordre, lancement, répartiteur
    │   ├── files.py          # fichiers produits, accès sécurisé
    │   └── system.py         # état de FFmpeg, du moteur JS, du dossier
    ├── templates/, static/   # interface (CSS à trois thèmes, JavaScript sans dépendance)
    ├── extension/            # extension de navigateur (envoi des cookies)
    └── tests/                # tests de l'application
```

**Aucune logique de téléchargement n'est dupliquée, ni entre YouTube et Facebook, ni entre le web et la CLI.** `core/` contient la logique pure : des fonctions de module, et des classes là où il y a un état ou des variantes (`Profile` et ses spécialisations, `DestinationDirectory`, `DownloadCommand`). `downloader/services/` enchaîne le traitement : `validators` (URL), `analysis` (options autorisées), `options` (validation du choix), `naming`, `cookies`, puis `runner.execute_download`, qui télécharge, collecte les fichiers, garantit le MP4 H.264 + AAC et produit les avertissements. Deux adaptateurs seulement : `runner.run_job` (progression et résultat enregistrés en base, pour la page web) et `downloader/cli.py` (questions et progression dans le terminal). Analyse (`/api/analyze/`) et téléchargement (`/api/downloads/`) sont deux étapes distinctes.

## API JSON

| Méthode et chemin | Rôle |
|---|---|
| `GET /api/status/` | Prérequis du serveur (FFmpeg, moteur JS, dossier) |
| `GET /api/platforms/` | Plateformes prises en charge (clé, nom, hôtes, exemple) ; sert à la détection pendant la saisie |
| `POST /api/analyze/` `{"url"}` | Valide l'URL, détecte la plateforme, lit les métadonnées, renvoie les options disponibles (dont `platform`) et un `analysis_id` |
| `POST /api/filename/` `{"analysis_id", "filename"}` | Valide le nom choisi : renvoie `{"filename", "notes"}` (nom retenu et modifications) ou une erreur (`invalid_filename`, `file_exists`) |
| `POST /api/downloads/` `{"analysis_id", "profile", "resolution", "audio_language", "subtitles": {"manual": [], "automatic": []}, "filename"}` | Après confirmation : valide les options contre l'analyse puis lance le téléchargement (201) ; si la vidéo est déjà en cours, renvoie la tâche existante (200) |
| `GET /api/downloads/` | Téléchargements récents |
| `GET /api/downloads/<id>/` | État, progression, erreur, fichiers |
| `DELETE /api/downloads/<id>/` | Supprime une tâche échouée ou annulée et les fichiers qu'elle a laissés (`409 not_deletable` sinon) ; la retire aussi de la liste d'attente |
| `POST /api/downloads/<id>/cancel/` | Annule |
| `POST /api/downloads/<id>/retry/` `{"filename"?}` | Relance une tâche échouée ou annulée, éventuellement sous un autre nom |
| `GET /api/downloads/<id>/files/<n>/check/` | Vérifie qu'un fichier terminé est lisible avant le transfert (erreur explicite sinon) |
| `GET /downloads/<id>/files/<n>/` | Télécharge un fichier terminé |
| `GET /waitlist/` | Page de la liste d'attente |
| `GET /api/waitlist/` | La liste dans l'ordre (fiche, options, état, tâche liée), `scheduled_count` et `capacity` |
| `POST /api/waitlist/` `{"url"}` ou `{"analysis_id", "profile", "resolution", …}` | Ajoute une vidéo (réglages par défaut, ou choix de la page Télécharger, au format de `POST /api/downloads/`) sans rien télécharger (201) ; refuse un doublon (`already_waiting`) ou un nom pris |
| `GET /api/waitlist/<id>/` | Les choix actuels (`values`, au format de `POST /api/downloads/`), l'analyse de la vidéo (`analysis` : formats, langues, sous-titres, nom proposé et limite) et la fiche de l'élément, pour préremplir le formulaire ; `409 item_started` si le téléchargement est lancé |
| `PATCH /api/waitlist/<id>/` `{"profile", "resolution", "audio_language", "subtitles", "filename"}` | Enregistre de nouveaux choix (mêmes contrôles qu'à l'ajout ; sans `filename`, le nom actuel est gardé) ; renvoie la liste ; `409 item_started` si déjà lancé, `409 file_exists` si le nom est pris |
| `DELETE /api/waitlist/<id>/` | Retire un élément (refusé tant que son téléchargement est en cours : `item_active`) |
| `POST /api/waitlist/reorder/` `{"order": [ids]}` | Nouvel ordre ; les éléments cités se répartissent les rangs qu'ils occupaient |
| `POST /api/waitlist/<id>/start/` | Lance l'élément, ou le planifie s'il n'y a plus de place (`scheduled: true`) |
| `POST /api/waitlist/start-all/` · `/stop/` · `/clear-finished/` | Planifie toute la liste · annule la planification · retire les terminées |

Les erreurs ont la forme `{"error": {"code", "message", "retryable", "detail"?}}` ; `detail` contient le texte technique d'origine (nettoyé des secrets : cookies, clé secrète, dossier personnel). Les requêtes POST exigent le jeton CSRF (en-tête `X-CSRFToken`) et une session ouverte (sinon `401`, code `auth_required`) ; une ressource d'un autre compte répond `404`.

## Sécurité

- **URL** : hôtes YouTube et Facebook uniquement (liste exacte dans `core/platforms.py`), schéma http(s), sans identifiants ni port personnalisé ; l'identifiant de la vidéo est extrait puis une URL canonique est reconstruite, seule transmise à yt-dlp. Cela écarte `file://`, les adresses internes et les paramètres de playlist.
- **Options** : toute option (format, résolution, langue, sous-titre) absente de l'analyse de la vidéo est refusée côté serveur.
- **Endpoints** : méthodes HTTP restreintes, protection CSRF avec réponses JSON, taille des requêtes limitée, analyses simultanées plafonnées, téléchargements simultanés plafonnés.
- **Fichiers** : le chemin servi vient de la base, jamais de la requête, et doit rester dans `YTMOVIE_DIR`.
- **Secrets** : clé, cookies et chemins privés ne sont jamais renvoyés ; les messages d'erreur de yt-dlp sont nettoyés.
- **Navigateur** : Content Security Policy stricte (ressources locales et miniatures YouTube et Facebook, dérivées de `core/platforms.py`), aucun contenu externe, textes affichés sans HTML interprété.
- **Authentification et isolation** : tout exige un compte connecté et chaque compte ne voit que ses données (voir [Comptes et authentification](#comptes-et-authentification)) ; la page et l'API des cookies exigent en plus un compte administrateur (voir [Cookies YouTube et Facebook](#cookies-youtube-et-facebook)). Ne pas laisser `DJANGO_DEBUG=True` ; derrière HTTPS, activer `DJANGO_SECURE_COOKIES`.

yt-dlp est lancé avec `--ignore-config` : un `yt-dlp.conf` personnel n'est pas appliqué à l'application web (la CLI, elle, le prend en compte).

## Plateformes prises en charge

| | YouTube | Facebook |
|---|---|---|
| Adresses acceptées | `youtube.com/watch`, `youtu.be`, `shorts`, `live`, `embed`, `music.youtube.com` | `facebook.com/watch/?v=`, `/reel/ID`, `/PAGE/videos/ID`, `/video.php?v=`, `/share/v|r|p/…`, `fb.watch/…`, publications `/PAGE/posts/ID`, `/groups/…/permalink/ID`, `permalink.php` |
| Refusées (message précis) | playlists, chaînes | pages, profils, groupes, listes et albums, photos, liens de redirection `l.facebook.com` |
| Formats | MP4 (H.264+AAC), WebM (VP9+Opus), MKV (AV1+Opus), automatique, selon ce que la vidéo propose | idem : seuls les formats réellement présents sont proposés ; "automatique" si Facebook ne donne que des fichiers sans codec annoncé |
| Langue audio | pistes détectées, français prioritaire | en général aucune indication : meilleure piste |
| Sous-titres | manuels et automatiques | ceux que yt-dlp lit (langue parfois approximative) |
| Pauses entre requêtes | historiques (2 s, 5 s pour les sous-titres) | 1 s |
| Moteur JavaScript | utile | inutile |
| Format privilégié | MP4 (H.264 + AAC) s'il existe, sinon repli yt-dlp | MP4 (H.264 + AAC) **toujours proposé et par défaut** ; fichier vérifié après le téléchargement, converti si nécessaire |

L'URL est toujours reconstruite sous une forme canonique avant d'être donnée à yt-dlp. Pour un lien court Facebook (`fb.watch`, `/share/…`), l'identifiant réel est lu par yt-dlp après l'analyse : il sert à retrouver les fichiers produits, mais n'apparaît pas dans leur nom. Ajouter un site que yt-dlp sait lire revient à ajouter une entrée dans `core/platforms.py` et à ajouter son analyseur d'URL dans `downloader/validators.py`.

### Compatibilité des fichiers Facebook (MP4 H.264 + AAC)

Après chaque téléchargement Facebook en MP4, `ffprobe` contrôle le fichier : conteneur MP4, vidéo H.264 en 8 bits 4:2:0 (les variantes 10 bits et 4:4:4 ne passent pas partout), audio AAC (ou absent), index placé au début. Ce qui est déjà conforme n'est pas touché. Sinon FFmpeg ne convertit que le nécessaire : l'image H.264 est copiée sans ré-encodage, seul l'audio est converti si besoin ; une vidéo VP9 ou autre est ré-encodée en H.264 (`libx264`, CRF 20) et l'audio en AAC 192 kbit/s. Le fichier d'origine n'est remplacé qu'une fois le résultat vérifié ; la progression s'affiche (« Conversion en MP4 »), l'annulation est possible, et une remarque indique ce qui a été converti. Si la conversion échoue, la tâche est en échec avec un message précis et le fichier téléchargé reste dans le dossier ; sans `ffprobe`, le fichier est conservé et un avertissement signale que sa compatibilité n'est pas vérifiée. Choisir le format WebM ou MKV désactive cette conversion (choix explicite de l'utilisateur). YouTube n'est pas concerné (drapeau `ensure_mp4` de `core/platforms.py`).

## Cookies YouTube et Facebook

Certaines vidéos (âge, vérification anti-robot, comptes connectés ; pour Facebook, vidéos d'un groupe, d'un profil restreint ou réservées aux connectés) exigent une session. La page **Cookies**  (lien en haut de l'accueil, `/settings/cookies/`) montre la source utilisée et permet de la configurer. Les installations existantes continuent de fonctionner sans rien changer : `YTMOVIE_COOKIES_FILE` et `YTMOVIE_COOKIES_FROM_BROWSER` sont toujours lus.

### Accès et sécurité

- La page et l'API exigent un compte de l'administration Django ([adresse configurable](#adresse-de-ladministration)) qui possède la permission `manage_cookies` (rôle Cookie Manager) ; un superutilisateur l'a d'office. Créer un compte : `python manage.py createsuperuser`. Le reste de l'application (téléchargements) reste ouvert comme avant.
- Protection CSRF, taille limitée (512 Ko), jeton d'import limité en essais (429 au-delà de 10 échecs en 10 minutes).
- Importer des cookies exige **HTTPS ou un accès depuis le serveur lui-même** (localhost, tunnel SSH). Sur un réseau local de confiance en HTTP, ajouter `YTMOVIE_ALLOW_INSECURE_COOKIES=True` à `.env` en connaissance de cause.
- Aucune valeur de cookie n'est affichée, renvoyée par l'API, ni écrite dans les journaux ou les messages d'erreur.

### Choix automatique de la source

En mode **Automatique** (défaut), la première source disponible est utilisée :

1. le fichier `YTMOVIE_COOKIES_FILE` ;
2. le navigateur `YTMOVIE_COOKIES_FROM_BROWSER` ;
3. un navigateur détecté sur le serveur, **en exécution locale seulement** (Firefox d'abord, puis Chrome, Chromium, Edge, Brave, Vivaldi, Opera…) ;
4. le fichier cookies.txt importé ;
5. aucun cookie.

Un choix explicite dans l'interface (navigateur et profil précis, fichier importé, aucun cookie) remplace ce mode, `.env` compris. **Importer un fichier ou recevoir celui d'une extension en fait la source utilisée.** Si la lecture d'un navigateur *détecté* échoue (base verrouillée, déchiffrement impossible), au plus deux navigateurs sont essayés puis la source suivante, et le problème est indiqué dans les avertissements du téléchargement. Une source choisie ou configurée par vous qui échoue n'est jamais contournée : l'erreur est affichée. Il n'y a aucune relance automatique.

### Exécution locale ou distante

`YTMOVIE_MODE=auto` considère le serveur distant s'il tourne dans une session SSH, un conteneur, Termux/proot ou sans session graphique ; sinon local. Un serveur distant **ne peut pas lire le navigateur de votre appareil** : utilisez l'import d'un fichier ou l'extension. Les navigateurs listés par la page sont toujours ceux du serveur. Forcer avec `YTMOVIE_MODE=local` ou `remote`.

### Navigateurs et profils

Pris en charge : tout ce que gère `--cookies-from-browser` de yt-dlp (Chrome, Chromium, Edge, Firefox, Brave, Opera, Vivaldi, Whale, Safari sous macOS). Les dossiers de profils viennent de yt-dlp (Windows, macOS, Linux, Flatpak, Snap) ; la détection vérifie seulement qu'une base de cookies existe et qu'elle est lisible, sans en lire le contenu. Sous Windows, fermez le navigateur avant l'extraction ; Chrome 127+ et Edge protègent leurs cookies par chiffrement lié à l'application : si la lecture échoue, utilisez Firefox, l'extension ou un cookies.txt.

### Fichier cookies.txt importé

Format Netscape, exporté depuis youtube.com et/ou facebook.com (un seul fichier peut contenir les deux) avec une extension comme « Get cookies.txt LOCALLY ». Le fichier est refusé s'il est vide, binaire, non UTF-8, en JSON, mal formé (les numéros de lignes fautives sont indiqués, jamais leur contenu), sans cookie YouTube/Google/Facebook ou entièrement expiré. Seuls ces cookies sont conservés. La vérification en ligne ne concerne que YouTube ; pour Facebook, un vrai téléchargement fait foi. Un fichier valide **ne prouve pas** que YouTube accepte la session : la page l'indique (« non vérifiée ») ; le bouton « Vérifier auprès de YouTube » interroge YouTube (résultat « inconnu » possible si sa page change), et un vrai téléchargement fait foi.

**Chiffrement au repos** : AES-256-GCM (pycryptodomex, déjà installé avec yt-dlp). La clé vient de `YTMOVIE_COOKIES_KEY` ou, à défaut, de `data/cookies.key` (droits 0600, créé au premier import). Sauvegardez la clé avec la base : sans elle, les cookies sont à réimporter. yt-dlp lit une copie déchiffrée temporaire (dossier 0700, écrasée puis supprimée à la fin) ; les cookies renouvelés par YouTube y sont récupérés et ré-enregistrés s'ils restent valides. « Supprimer » écrase puis efface le fichier (l'écrasement n'est pas garanti sur SSD, d'où le chiffrement). `data/` est dans `.gitignore`.

### Extension de navigateur et agent local

Sur un serveur distant, la page crée un **jeton d'import** (affiché une seule fois, seule son empreinte SHA-256 est conservée, valable 30 jours, révocable) qui n'autorise **que** l'import de cookies.

- **Extension** (Chrome, Edge, Brave, Opera, Vivaldi, Firefox) : téléchargeable depuis la page, installation décrite dans son `README.txt`. Elle ne lit que les cookies youtube.com/google.com, uniquement au clic, demande au navigateur l'autorisation de contacter votre serveur, et exige HTTPS (sauf localhost ou accord explicite).
- **Agent local** : `python agent/ytmovie_cookie_agent.py --server https://mon-serveur:8100 --browser firefox` lit les cookies d'un navigateur de la machine où il s'exécute (via yt-dlp) et les envoie ; le jeton est saisi au clavier ou lu dans `YTMOVIE_TOKEN`.

### Erreurs et diagnostic

Les échecs d'authentification donnent un conseil adapté à la source utilisée (aucun cookie : comment en configurer ; cookies utilisés : probablement expirés). Codes dédiés : `cookies_browser_not_found`, `cookies_browser_locked`, `cookies_decrypt`, `cookies_browser_unsupported`, `cookies_file_invalid`, `login_required`, `bot_check`. La page affiche aussi le dernier échec d'authentification et le résultat de la dernière vérification.

### API

| Méthode et chemin | Rôle |
|---|---|
| `GET /api/cookies/` | Source active, ordre d'essai, environnement, fichier importé (description seulement), jetons |
| `GET /api/cookies/browsers/?refresh=1` | Navigateurs et profils détectés |
| `POST /api/cookies/config/` `{"mode", "browser", "profile"}` | Choisit la source |
| `POST /api/cookies/import/` (multipart `file`, ou JSON `{"cookies"}`) / `DELETE` | Importe (valide, chiffre) / supprime |
| `POST /api/cookies/check/` `{"live"}` | Vérifie la source |
| `POST /api/cookies/tokens/` `{"label"}` / `DELETE /api/cookies/tokens/<id>/` | Crée / révoque un jeton |
| `POST /api/cookies/agent-import/` | Import avec `Authorization: Bearer <jeton>` (sans session ni CSRF) |

## Performances

Les réglages de vitesse ont été décidés après mesure, pas à l'intuition. Tout est automatique, d'après les cœurs et la mémoire de la machine (voir `core/hardware.py`), et chaque réglage peut être forcé dans `.env` (voir [Configuration](#configuration-env)). Dans les mesures ci-dessous, le serveur de test plafonne le débit **par connexion**, comme le font de nombreux CDN.

**1. Réutilisation de l'analyse (téléchargement).** Sans elle, chaque téléchargement refaisait l'extraction complète déjà faite par l'analyse, avec les pauses entre requêtes qui protègent contre le blocage (`--sleep-requests 2` pour YouTube). Chaque extraction coûte `(requêtes − 1) × 2 s` d'attente pure, avant le premier octet. Mesuré avec le vrai code de pauses de yt-dlp : 3 requêtes d'extraction = 4,0 s, 5 = 8,1 s, 8 = 14,2 s, tout économisé quand l'analyse est réutilisée. Le nombre réel de requêtes de YouTube n'a pas pu être mesuré (pas d'accès au site depuis l'environnement de test) : d'après le code de yt-dlp, une extraction YouTube interroge au moins 2 clients (`tv_samsung` et `visionos`) en plus des requêtes annexes : le gain est probablement de plusieurs secondes par téléchargement, sans que je puisse le chiffrer. L'analyse est gardée 10 minutes, en mémoire du processus seulement (jamais sur disque ni en base : elle contient des adresses signées). Si elle manque, a expiré, ou si le site refuse l'adresse (HTTP 403, expiration), le téléchargement refait l'extraction habituelle : il n'y a pas de cas où cette mémoire fait échouer un téléchargement. Une annulation n'est jamais interprétée comme un échec.

**2. Fragments en parallèle (téléchargement).** `--concurrent-fragments` télécharge plusieurs fragments HLS/DASH à la fois (Facebook, flux DASH). Flux HLS de 31 Mo, 1,5 Mo/s par connexion :

| Fragments en parallèle | 1 | 2 | 4 | 8 | 16 |
|---|---|---|---|---|---|
| Durée (yt-dlp seul) | 25,4 s | 13,2 s | 7,3 s | 4,2 s | 2,7 s |
| Mémoire du processus | 59,5 Mo | 62,4 Mo | 65,5 Mo | 71,3 Mo | 77,0 Mo |

Par le vrai chemin de l'application (`execute_download`, qui inclut ~5 s de pauses d'extraction) : 30,6 s, 17,4 s, 11,5 s, 8,4 s pour 1, 2, 4, 8 fragments. Le processeur ne bouge pas (≈ 0,8 s). Le budget est de 8 connexions **partagées** entre les téléchargements simultanés (4 chacun avec la valeur par défaut de deux tâches ; 2 si la machine a moins de 1,5 Go de mémoire) : plus n'apporterait qu'à un lien très rapide, et multiplierait les requêtes envoyées au site. Ce réglage n'a **aucun effet** sur un fichier non fragmenté : les formats YouTube classiques sont téléchargés en un flux, et leur vitesse est celle de votre connexion.

**3. Fusion vidéo + audio : rien à régler.** yt-dlp fusionne par copie de flux (`-c copy`), sans décodage ni encodage : aucun codec ni thread à optimiser, la durée est celle d'une copie du fichier (0,3 s pour 374 Mo, 1080p H.264 + AAC, en cache disque ; elle dépend de votre disque). yt-dlp ajoute déjà `-movflags +faststart`, et `mediacheck` constate que le fichier est conforme sans le réécrire (0,04 s). Ces deux points ont été vérifiés et laissés tels quels.

**4. Conversion H.264 (seulement quand elle est nécessaire).** Le ré-encodage ne se produit que si la vidéo n'est pas déjà H.264 en yuv420p (par exemple une vidéo Facebook dans un autre codec) ; sinon les flux sont copiés. Pour cette conversion :

- *Préréglage* : `veryfast` remplace `fast`, à la même qualité (CRF 20). Mesuré sur deux contenus de 720p, 6 s (médiane de 3 passes entrelacées) : durée −5 %, fichier **−32 %** et **−28 %**, SSIM 0,9256 contre 0,9245 et 0,9301 contre 0,9302 (qualité identique). Le gain de vitesse est modeste sur cette machine ; avec un build x264 plus courant il est généralement plus net, mais je ne l'ai pas mesuré. `YTMOVIE_X264_PRESET=fast` rétablit l'ancien réglage.
- *Fils* : par défaut FFmpeg en prend autant qu'il veut. Or la mémoire croît avec le nombre de fils, sans gain de vitesse au-delà des cœurs : en 1080p, 222 Mo à 1 fil, 274 Mo à 2, 318 Mo à 4, 401 Mo à 8, 581 Mo à 16. L'application borne désormais les fils à `cœurs ÷ tâches actives` (8 au plus, 2 si la mémoire est faible), pour que plusieurs conversions ne se disputent pas le processeur.
- Les cœurs et la mémoire tiennent compte de l'affinité du processus et des limites d'un conteneur (Docker `--cpus`, `--memory`).

**Ce qui n'a pas été changé, volontairement.** Les pauses `--sleep-requests` et `--sleep-subtitles` protègent contre les blocages (HTTP 429) : elles restent, et la réutilisation de l'analyse en évite l'essentiel pour le téléchargement. Pas de `aria2c` : dépendance externe, et gain nul sur les formats YouTube classiques déjà servis par morceaux.

**Limites des mesures.** Environnement de test : 1 cœur, 4 Go de RAM, sans accès à YouTube ni à Facebook. Le gain des fils FFmpeg sur plusieurs cœurs n'a donc pas pu être mesuré (le plafond de mémoire, lui, l'a été), la détection de la mémoire sous Windows n'a pas pu être testée, et le gain réel de la réutilisation sur YouTube est une estimation (le mécanisme, lui, est mesuré). Pour mesurer chez vous : relevez la durée d'un téléchargement avec `YTMOVIE_REUSE_ANALYSIS=False` puis `True`, et `YTMOVIE_FRAGMENT_THREADS=1` puis `auto`.

## Tests

```bash
python manage.py test
```

Les tests n'ont besoin ni d'Internet ni de YouTube : l'analyse est testée sur des fiches vidéo réalistes, et le téléchargement réel par yt-dlp est testé contre un petit serveur HTTP local (progression, erreur réseau, annulation, reprise, parcours complet URL, analyse, choix, confirmation, téléchargement, accès au fichier). Les tests de `core/` vérifient la ligne de commande yt-dlp (identique à celle d'origine pour YouTube) et la conversion MP4 avec de vraies vidéos FFmpeg ; ceux de la CLI (`downloader/tests/test_cli.py`) vérifient qu'elle fait les mêmes choix que la page web (options par défaut, cookies, noms, erreurs).

La liste d'attente a ses propres tests (`downloader/tests/test_waitlist.py` : API, ordre, planification, persistance, et deux parcours réels avec téléchargement contre le serveur HTTP local). L'ajout avec options et la modification des réglages sont couverts par `downloader/tests/test_waitlist_edit.py` (enregistrement en base, application au téléchargement futur, validation, éléments déjà lancés, anciens éléments, isolation entre comptes). La logique de suivi de l'interface (`static/downloader/js/jobs.js`, `waitlist-logic.js` et `options-logic.js` : états, libellés, ordre, garde d'ordre des réponses, cadence) est testée avec Node (`node --test downloader/tests/js/*.test.mjs`) ; `python manage.py test` l'exécute aussi (ignoré si Node est absent) et vérifie que chaque élément et chaque icône utilisés par le JavaScript existent dans les templates.

Trois niveaux :

| Niveau | Contenu | Commande |
|---|---|---|
| Unitaires et intégration (Django) | services, API, comptes, CLI, fichiers, agent | `python manage.py test --exclude-tag=e2e` |
| JavaScript | modules sans DOM et client API | `node --test downloader/tests/js/*.test.mjs` |
| Bout en bout (facultatif) | connexion, analyse, confirmation, liste d'attente dans Chromium | `YTMOVIE_E2E=1 python manage.py test --tag=e2e` |


Qualité du JavaScript (ESLint, types vérifiés par TypeScript, tests Node) : `npm install` puis `npm run check`.

```bash
python manage.py check                       # configuration et prérequis
python manage.py makemigrations --check      # migrations à jour
```

## Ligne de commande (CLI)

La CLI est un second écran pour **les mêmes services que l'interface web** : mêmes plateformes (YouTube et Facebook, détectées d'après l'URL), mêmes options (format, résolution, langue audio, sous-titres) proposées d'après ce que la vidéo offre réellement, même choix du nom du fichier, même garantie MP4 H.264 + AAC pour Facebook, mêmes messages d'erreur, et **les mêmes cookies**.

```bash
./core/ytmovie.sh                          # mode interactif, l'URL est demandée
./core/ytmovie.sh "https://youtu.be/XXXX"  # YouTube ou Facebook, détecté automatiquement
./core/ytmovie.sh "URL" -o ~/Videos/Cours  # dossier de destination
./core/ytmovie.sh "URL" -n "Cours partie 1"   # nom du fichier (sinon : titre original, sans identifiant)
./core/ytmovie.sh "URL" -y                 # aucune question : valeurs par défaut de la page web
./core/ytmovie.sh "URL" -y --profile mp4 -q 720 --audio-lang fr-FR --subs fr,en --auto-subs fr
./core/ytmovie.sh "URL" --cookies-from-browser firefox   # remplace les cookies habituels, une fois
./core/ytmovie.sh "URL" --cookies cookies.txt            # idem avec un fichier
./core/ytmovie.sh --update                 # prépare ou met à jour .venv et yt-dlp
./core/ytmovie.sh --reset                  # supprime .venv (recréé au prochain lancement)
python manage.py ytmovie "URL" -y          # même programme, depuis l'environnement du projet
```

Sous Windows : `py core\ytmovie.py [URL] [options]` (`--update` et `--reset` y fonctionnent aussi). Toutes les options : `./core/ytmovie.sh --help` (une description sommaire s'affiche tant que l'environnement n'est pas installé : l'aide ne déclenche jamais d'installation).

**Trois points d'entrée, un seul comportement.** `./core/ytmovie.sh`, `python core/ytmovie.py` et `python manage.py ytmovie` exécutent le même code (`downloader/cli.py`) : mêmes options et mêmes valeurs par défaut, même configuration `.env`, même base, mêmes messages d'erreur et mêmes codes de sortie. Un test automatique lance les trois sur une copie du projet et compare leurs sorties. Les lanceurs préparent l'environnement ; `manage.py` s'exécute dans celui où vous le lancez (normalement `.venv`) ; Django y ajoute ses options habituelles (`--settings`, `-v`…).

**Un seul environnement virtuel : `.venv` à la racine du projet**, celui du démarrage rapide, partagé par le serveur web, `manage.py` et les lanceurs (plus de `core/.venv` : si vous en aviez un, vous pouvez le supprimer). Les lanceurs :
- utilisent `.venv` dès qu'il existe, quel que soit l'interpréteur depuis lequel vous les appelez, et y installent ce qui manque de `requirements.txt` ;
- le créent s'il n'existe pas et que l'interpréteur courant n'a pas toutes les dépendances (s'il les a déjà, par exemple dans un autre environnement activé, il est utilisé tel quel) ;
- retrouvent la racine du projet d'après l'emplacement réel du script, donc depuis n'importe quel dossier et même par un lien symbolique ;
- ne suppriment jamais un `.venv` qu'ils ne reconnaissent pas : `--reset` exige un vrai environnement virtuel (`pyvenv.cfg`) et refuse de s'exécuter depuis l'intérieur de `.venv` (tapez d'abord `deactivate`).

**Ce qui est partagé avec l'interface web**
- **Configuration** : le fichier `.env` (`YTMOVIE_DIR`, `YTMOVIE_COOKIES_FILE`, `YTMOVIE_COOKIES_FROM_BROWSER`, `YTMOVIE_DATA_DIR`…) et la base `db.sqlite3` du projet, validés de la même façon quel que soit le point d'entrée : une configuration invalide (par exemple deux sources de cookies) est un message d'erreur clair, pas une trace d'appels. Au premier lancement, la CLI crée la base si besoin (`migrate`), y compris avec `python manage.py ytmovie` ; aucun `DJANGO_SECRET_KEY` n'est exigé pour elle. Dossier de destination : option `-o`, sinon `YTMOVIE_DIR`, sinon le dossier par défaut du système.
- **Cookies** : même sélection que la page *Cookies* (mode choisi dans l'interface, sinon `.env`, sinon navigateur détecté, sinon le `cookies.txt` importé, chiffré dans `YTMOVIE_DATA_DIR`). Un `cookies.txt` importé depuis l'interface (ou par l'extension) sert donc à la CLI sans rien refaire, et inversement les cookies renouvelés par yt-dlp sont remis à jour dans le magasin commun. La source utilisée est affichée avant le téléchargement. `--cookies` et `--cookies-from-browser` ne remplacent la configuration que pour la commande en cours et ne la modifient pas.
- **Noms de fichiers** : titre original sans identifiant, `Titre (2)` si le nom existe déjà, nom saisi nettoyé et refusé s'il est déjà pris, jamais écrasé.
- **MP4 H.264 + AAC** : pour Facebook, vérification puis conversion après le téléchargement, avec progression (voir plus haut). `--profile webm|mkv|auto` désactive la conversion.
- **Erreurs** : toutes présentées sur la sortie d'erreur, jamais en trace d'appels (sauf avec `YTMOVIE_DEBUG=1`) ; même classification et mêmes messages (« Facebook exige une connexion… », « YouTube limite temporairement… ») avec les détails techniques en dessous ; code de sortie 0 (réussi), 1 (erreur), 2 (adresse ou option invalide), 130 (interrompu : les fichiers partiels sont conservés et repris à la relance).

Le sélecteur de formats (commun au web et à la CLI) essaie, dans l'ordre : MP4/H.264 avec audio AAC de la langue choisie, puis sans préférence de langue, puis tout audio, puis des replis sans contrainte de codec, toujours dans la limite de résolution.

Prérequis : les mêmes que l'application (Python 3.12+, FFmpeg). FFmpeg est vérifié avant toute installation : sans lui, le lanceur s'arrête avec les commandes d'installation, sans avoir préparé `.venv` pour rien.

## Mise à jour

YouTube change régulièrement : garder yt-dlp à jour règle la plupart des erreurs.

```bash
./core/ytmovie.sh --update              # met à jour yt-dlp dans .venv (valable pour le web, manage.py et la CLI)
pip install -U "yt-dlp[default]"        # équivalent, depuis l'environnement activé
```

Redémarrer ensuite le serveur Django.

## Dépannage

**Bandeau « FFmpeg introuvable »** : installer FFmpeg et vérifier `ffmpeg -version` dans le terminal qui lance le serveur. Sous Windows, rouvrir PowerShell après modification du `PATH`.

**« Aucun moteur JavaScript » ou qualités manquantes** : installer Node.js ou Deno et vérifier `node --version` dans le même terminal (avec nvm, le `PATH` doit y être chargé).

**`Sign in to confirm you're not a bot`** : mettre yt-dlp à jour, puis renseigner `YTMOVIE_COOKIES_FROM_BROWSER=firefox` (ou `YTMOVIE_COOKIES_FILE`) dans `.env` et redémarrer le serveur. Des cookies expirés produisent la même erreur : les réexporter.

**`DJANGO_SECRET_KEY est absent`** : créer `.env` à partir de `.env.example` et renseigner la clé.

**`Invalid HTTP_HOST header`** : ajouter l'adresse utilisée à `DJANGO_ALLOWED_HOSTS`.

**Erreur 403 (CSRF) en HTTPS ou derrière un proxy** : renseigner `DJANGO_CSRF_TRUSTED_ORIGINS` avec l'origine complète (`https://mon-serveur`).

**`[Errno 36] File name too long`** : le nom dépasse la limite du système de fichiers du serveur. L'application la détecte et raccourcit le nom ; si l'erreur survient quand même, utiliser « Renommer et réessayer ». La CLI, comme le web, raccourcit le titre à la limite du système de fichiers.

**Destination inaccessible** : vérifier que le dossier existe, que le volume est monté et qu'il est accessible en écriture, ou choisir un autre `YTMOVIE_DIR`.

**Téléchargement « interrompu »** : le serveur a été arrêté pendant le téléchargement. Utiliser « Réessayer » : les fichiers partiels sont repris.

**Facebook : « exige une connexion » ou « Aucune vidéo n'a pu être lue »** : la vidéo n'est pas publique (groupe, profil restreint, âge). Si elle s'affiche dans votre navigateur connecté, configurer des cookies Facebook (page Cookies, ou `YTMOVIE_COOKIES_FROM_BROWSER`). Sinon mettre yt-dlp à jour : Facebook change souvent.

**Facebook : `impersonate target … not available`** : `pip install -U curl_cffi` puis redémarrer.

**Les miniatures Facebook ne s'affichent pas** : les adresses de miniatures Facebook expirent ; relancer l'analyse. Le téléchargement n'en dépend pas.

**Une résolution ou une langue n'est pas proposée** : l'interface ne montre que ce que YouTube fournit pour cette vidéo, avec le moteur JavaScript disponible.

**Le MP4 ne se lit pas sur un ancien lecteur** : choisir MP4 (H.264 + AAC), le plus compatible ; WebM et MKV demandent des lecteurs récents.

## Utilisation responsable

Ne télécharger que des contenus que vous avez le droit de télécharger. Respectez le droit d'auteur, les conditions d'utilisation de YouTube et de Facebook et la législation de votre pays.

---

Construit sur [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/) et [Django](https://www.djangoproject.com/). Police Archivo (licence SIL OFL, voir `downloader/static/downloader/fonts/OFL-Archivo.txt`).

## API (Django REST Framework)

Les routes `/api/…` sont des vues DRF. Après une mise à jour : `pip install -r requirements.txt` (aucune migration).

- `downloader/api/` : classe de base, authentification (session ou jeton), permissions, serializers, erreurs.
- `downloader/services/` : logique métier. Les vues valident, appellent un service et sérialisent.
- Une nouvelle vue hérite de `BaseAPIView` : compte connecté exigé, CSRF, JSON uniquement, `Cache-Control: no-store`.
  Filtrez toujours les objets par `owner=request.user`.
- Erreurs : `{"error": {"code", "message", "retryable", "detail"?}}`.
- Un corps de requête doit être en `application/json` (ou `multipart/form-data` pour les cookies), sinon 415.
- Les analyses sont limitées à `YTMOVIE_ANALYZE_MAX_PER_MINUTE` (60) par compte, puis 429.

## Frontend React

    cd backend && python manage.py migrate && python manage.py runserver
    cd frontend && npm install && npm run dev        # http://localhost:5173

Aperçu local du build : `npm run build && npm run start` (`vite preview` n'est pas un serveur de production).

En production, `npm run build` produit des fichiers statiques dans `frontend/build/client/` : un serveur web
les sert (avec repli sur `index.html`) et relaie `/api/`, `/static/` et l'adresse d'administration vers Django.
Exemple Caddy, à adapter (domaine, chemin, `DJANGO_ADMIN_URL`) :

    ytmovie.example.org {
        @django path /api/* /static/* /coulisses-7f3k9q/*
        handle @django {
            reverse_proxy 127.0.0.1:8000
        }
        handle {
            root * /chemin/vers/frontend/build/client
            try_files {path} /index.html
            file_server
        }
    }

Attention : derrière un relais sur la même machine, Django voit toutes les requêtes venir de `127.0.0.1`.
Il les considère donc comme locales, y compris pour autoriser l’import de cookies : n’exposez pas le
relais en HTTP non chiffré.

Variable `DJANGO_URL` : adresse de Django
(défaut http://127.0.0.1:8000). Accès par le réseau local : ajouter `--host` à la commande
et l'adresse IP à `DJANGO_ALLOWED_HOSTS` dans `backend/.env`.

## Backend : API seule (DRF)

Les pages HTML de Django ont été supprimées ; les sections ci-dessus qui décrivent les templates,
`static/downloader/` ou les adresses `/accounts/…` et `/settings/cookies/` sont obsolètes.
Toutes les routes sont sous `/api/` (comptes : `/api/auth/`), sauf l'administration Django.
L'interface est le dossier `frontend/`, qui doit être lancé en plus de Django.

## Rôles et permissions

Les rôles sont des groupes Django ; un compte peut en cumuler plusieurs. Après une mise à jour : `python manage.py migrate`.

| Rôle | Permissions | Accès |
|---|---|---|
| User (par défaut) | `downloader.use_downloader` | téléchargements, liste d'attente, état du serveur |
| Cookie Manager | `downloader.manage_cookies` | page et API des cookies (plus besoin d'être « staff ») |
| Admin | `auth.view_user`, `auth.change_user` | page « Utilisateurs » (`/api/users/`) |

Le premier administrateur se crée avec `python manage.py createsuperuser` (un superutilisateur a tous les droits). Les jetons d'import de cookies ne sont liés à aucun compte : révoquez-les quand vous retirez le rôle Cookie Manager.
