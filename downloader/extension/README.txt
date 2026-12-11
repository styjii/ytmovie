Extension YTMovie : envoi des cookies YouTube vers votre serveur
================================================================
1. Dans YTMovie : Cookies YouTube > Extension ou agent local > créer un jeton (il n'est affiché qu'une fois).
2. Installer l'extension :
   - Chrome / Edge / Brave / Opera / Vivaldi : chrome://extensions (ou edge://extensions...), activer le
     « mode développeur », « Charger l'extension non empaquetée », choisir ce dossier.
   - Firefox : about:debugging > Ce Firefox > « Charger un module complémentaire temporaire » > manifest.json
     (temporaire : à recharger après chaque redémarrage de Firefox).
3. Ouvrir youtube.com, vous y connecter, puis cliquer sur l'icône de l'extension : adresse du serveur + jeton,
   puis « Envoyer ». Le navigateur demande l'autorisation de contacter ce serveur : c'est volontaire.
Sécurité : l'extension ne lit que les cookies youtube.com et google.com, uniquement quand vous cliquez ;
HTTPS est exigé (sauf localhost ou accord explicite). Révoquez le jeton dans YTMovie pour couper l'accès.
