# WiFiMouse Android

Application Android installable qui reprend directement l'interface web WiFiMouse dans une WebView. Le rendu, les commandes et les panneaux sont ceux de `index.html` : il n'y a plus de seconde interface native à maintenir. Le serveur Python Windows reste le backend.

## État actuel

Branche de développement : `feature/android-native` — version `0.2.0`.

- Écran initial Android pour saisir et mémoriser l'adresse IPv4 du PC.
- Chargement de l'interface web servie par le PC à `http://ADRESSE_IP:8765/`.
- Authentification par PIN et mémorisation du jeton dans le stockage local de la WebView, comme dans le navigateur.
- JavaScript, WebSocket, stockage local et API HTTP activés pour réutiliser toutes les fonctions exposées par la version web.
- Sélecteur Android pour choisir les fichiers à envoyer depuis le téléphone.
- Téléchargements HTTP directs transmis au gestionnaire de téléchargements Android.

L'interface web contient notamment le pavé tactile, le clavier, les commandes multimédia, le réglage de luminosité, le gestionnaire d'applications, la navigation et le transfert de fichiers, ainsi que le bureau à distance lorsque les dépendances serveur correspondantes sont installées.

## Prérequis

- Téléphone et PC sur le même réseau local.
- Serveur WiFiMouse démarré sur le PC, accessible sur le port TCP 8765.
- Android 8.0 ou ultérieur.

## Première connexion

1. Démarrer le serveur WiFiMouse sur Windows.
2. Relever l'adresse IPv4 locale du PC.
3. Ouvrir WiFiMouse Android et saisir cette adresse (sans `http://` ni port).
4. La page web WiFiMouse s'ouvre dans l'application. Saisir le PIN affiché par le serveur.
5. Les connexions suivantes réutilisent le jeton enregistré par la page web.

Pour changer l'adresse du PC, utiliser le bouton Retour Android puis **Changer l'adresse du PC**.

## Compilation

Depuis le dossier `android/` :

```bash
gradle assembleDebug
```

Le workflow GitHub Actions **Android APK** compile le client et dépose l'APK debug en artefact téléchargeable depuis l'exécution du workflow. Une APK debug n'est pas une version de production signée.

## Distribution

Obtainium et Orion Store sont prévus après validation sur appareils réels, création d'une clé de signature de publication et génération d'une version release. Aucune release publique n'est créée par ce workflow.

## Sécurité et limites

Le PIN sert au premier appairage. La liaison réseau reste en HTTP/WebSocket non chiffré sur le réseau local, car le serveur actuel ne fournit pas TLS. Utiliser uniquement un réseau local de confiance et ne jamais rediriger le port 8765 vers Internet.

L'application reste en développement tant que les tests sur un téléphone Android réel et le PC Windows n'ont pas été réalisés. Certaines fonctions du navigateur, notamment les téléchargements de fichiers générés en mémoire par JavaScript, peuvent nécessiter une adaptation spécifique à Android WebView.
