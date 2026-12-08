# WiFiMouse Android

Client Android natif Kotlin / Jetpack Compose du projet WiFiMouse. Le serveur Python Windows existant reste le backend : cette application ne le remplace pas.

## État actuel

Branche de développement : `feature/android-native` — version `0.1.0`.

Fonctions intégrées dans le client natif :
- Connexion au serveur PC par WebSocket sur le réseau local.
- Premier appairage par PIN, puis réutilisation d'un jeton d'appareil.
- Stockage du jeton chiffré avec AES-GCM et une clé Android Keystore.
- Pavé tactile avec déplacement, toucher pour clic gauche, appui long pour clic droit, double-clic et clic molette.
- Mode défilement.
- Raccourcis clavier, flèches directionnelles et envoi de texte.
- Commandes multimédia, volume, muet, luminosité (si disponible sur le PC), verrouillage et mise en veille.
- Liste des applications renvoyée par le serveur et lancement à distance.

Fonctions du serveur web qui ne sont pas encore reproduites dans l'application native :
- Découverte automatique du PC.
- Transfert et navigation dans les fichiers.
- Bureau à distance / flux vidéo.
- Gestion et édition de la liste des applications depuis le téléphone.
- Reconnexion automatique après perte réseau ou sortie de veille.

## Prérequis

- Android Studio récent, JDK 17 et Android SDK 35.
- Téléphone et PC sur le même réseau local.
- Serveur WiFiMouse démarré sur le PC, accessible sur le port TCP 8765.

## Connexion

1. Démarrer le serveur WiFiMouse sur Windows.
2. Relever l'adresse IP locale et le PIN affichés dans la fenêtre du serveur.
3. Dans l'application, saisir l'adresse IP du PC et le PIN à quatre chiffres.
4. Appuyer sur **Connecter**. Lors des connexions suivantes, le jeton enregistré est réutilisé.

L'adresse attendue est l'IPv4 locale seule, par exemple `192.168.1.20`. Le serveur écoute sur `ws://ADRESSE_IP:8765/ws`.

## Compilation

Depuis le dossier `android/` :

```bash
gradle assembleDebug
```

APK debug : `app/build/outputs/apk/debug/app-debug.apk`.

Le workflow GitHub Actions **Android APK** compile le client et dépose l'APK debug en artefact téléchargeable depuis l'exécution du workflow. Une APK debug n'est pas une version de production signée.

## Distribution

Obtainium et Orion Store sont prévus après validation sur appareils réels, création d'une clé de signature de publication et génération d'une version release. Aucune release publique n'est créée par ce workflow.

## Sécurité et limites

Le PIN sert au premier appairage ; le jeton persistant est chiffré au repos avec Android Keystore. La liaison réseau reste en WebSocket non chiffré (`ws://`) car le serveur actuel ne fournit pas TLS. Utiliser uniquement un réseau local de confiance et ne jamais rediriger le port 8765 vers Internet.

L'application reste en développement tant que les tests sur un téléphone Android réel et le PC Windows n'ont pas été réalisés.