# WiFi Mouse

Pilote ton PC Windows depuis ton téléphone via le même réseau Wi-Fi : trackpad, clics, clavier, commandes multimédia, lanceur d'applications, bureau à distance et transfert de fichiers.

## Installation

1. Installe Python 3.10 ou plus récent sur le PC.
2. Télécharge ou clone ce dépôt sur le PC.
3. Lance `start.bat` (les dépendances sont installées automatiquement).
4. Garde la fenêtre du serveur ouverte. Elle affiche l'adresse locale et un PIN à 6 chiffres.
5. Depuis le téléphone connecté au même Wi-Fi, ouvre l'adresse indiquée et saisis le PIN.

L'appareil est ensuite mémorisé localement dans `trusted.json`. Ce fichier contient des jetons privés : ne le partage pas et ne l'ajoute jamais au dépôt.

## Utilisation

- Zone centrale : déplacer le curseur.
- Un doigt : déplacer le curseur ; deux doigts : faire défiler.
- Bouton central : maintenir puis glisser vers le haut ou le bas pour faire défiler ; un appui simple envoie un clic milieu.
- Menu > Réglages : vitesse du curseur, vitesse de défilement et luminosité de l'écran (si le PC et son écran la prennent en charge).
- Bureau à distance : nécessite `mss` et `Pillow`.

## Sécurité

WiFi Mouse est conçu pour un réseau local de confiance. Le serveur écoute sur le réseau local pour être joignable depuis le téléphone ; n'expose pas le port 8765 sur Internet et utilise un réseau Wi-Fi protégé. Les appareils appairés sont enregistrés localement dans `trusted.json`, ignoré par Git. Cette mise à jour retire du dépôt les anciens jetons exposés : après installation, chaque téléphone devra être appairé à nouveau avec le nouveau PIN. Après une première installation, seuls les appareils appairés peuvent utiliser les commandes et les API fichiers. Les tentatives PIN sont limitées avec un blocage temporaire par adresse IP.

Le trafic local HTTP/WebSocket n'est pas chiffré : évite les réseaux publics ou partagés.

## Dépendances

Elles sont listées dans `requirements.txt` et installées par `start.bat`.
