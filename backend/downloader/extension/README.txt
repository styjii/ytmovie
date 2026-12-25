Extension YTMovie : envoi des cookies YouTube et Facebook vers votre serveur
===========================================================================
1. Dans YTMovie : Cookies > Extension ou agent local > créer un jeton (il n'est affiché qu'une fois).
2. Installer l'extension :
   - Chrome / Edge / Brave / Opera / Vivaldi : chrome://extensions (ou edge://extensions...), activer le
     « mode développeur », « Charger l'extension non empaquetée », choisir ce dossier.
   - Firefox : about:debugging > Ce Firefox > « Charger un module complémentaire temporaire » > manifest.json
     (temporaire : à recharger après chaque redémarrage de Firefox).
3. Ouvrir youtube.com et/ou facebook.com, vous y connecter, puis cliquer sur l'icône de l'extension : adresse du serveur + jeton,
   puis « Envoyer ». Le navigateur demande l'autorisation de contacter ce serveur : c'est volontaire.
Sécurité : l'extension ne lit que les cookies youtube.com, google.com et facebook.com, uniquement quand vous cliquez ;
HTTPS est exigé (sauf localhost ou accord explicite). Les cookies envoyés remplacent l'import précédent : envoyez-les une fois connecté aux deux sites si vous
utilisez les deux. Mise à jour depuis la version 1.0 : rechargez l'extension et acceptez la nouvelle permission
(facebook.com). Révoquez le jeton dans YTMovie pour couper l'accès.
