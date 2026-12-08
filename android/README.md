# WiFiMouse Android

Client Android natif expérimental de WiFiMouse. Le serveur Windows Python existant reste nécessaire et n'est pas remplacé.

## État

Version de développement 0.1.0. Cette application est une première base technique, pas encore une version stable.

Fonctions présentes : connexion WebSocket au serveur, appairage par PIN, réutilisation du jeton d'appareil, trackpad (déplacement), clics gauche/droit, raccourcis simples et envoi de texte.

Fonctions encore à intégrer ou valider : découverte automatique du PC, gestes multitouch et tap-to-click, stockage chiffré du jeton, reconnexion après veille, télécommande média complète, luminosité, transfert de fichiers et bureau à distance.

## Prérequis

- Android Studio récent
- JDK 17
- Android SDK 35
- Le PC et le téléphone connectés au même réseau local
- Le serveur WiFiMouse démarré sur le PC et accessible sur le port TCP 8765

## Connexion

1. Démarrer WiFiMouse sur le PC.
2. Récupérer le PIN affiché par le serveur.
3. Dans l'application, saisir l'adresse IPv4 locale du PC (sans `http://`) et le PIN.
4. Appuyer sur Connecter. Après l'appairage, le serveur fournit un jeton réutilisé lors des connexions suivantes.

Le protocole actuel utilise `ws://ADRESSE_IP:8765/ws`. Il n'est pas chiffré : utiliser uniquement un réseau local de confiance. Ne pas exposer le port 8765 sur Internet.

## Compilation

Depuis le dossier `android/` :

```bash
gradle assembleDebug
```

APK debug : `app/build/outputs/apk/debug/app-debug.apk`.

Le workflow GitHub Actions « Android APK » compile automatiquement la branche de développement et conserve l'APK comme artefact de workflow. Il ne publie pas de release publique et ne signe pas encore une version de production.

## Distribution

Obtainium sera configuré pour suivre les GitHub Releases une fois qu'une version stable signée sera publiée. La soumission à Orion Store est une étape ultérieure, après tests et préparation des métadonnées.

## Sécurité

Le serveur actuel utilise un PIN temporaire au démarrage puis un jeton d'appareil. Cette version de développement ne doit pas être distribuée comme version publique : le stockage du jeton doit encore être durci et le protocole HTTP local n'offre pas de chiffrement.
