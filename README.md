# WiFi Mouse

Pilote ton PC Windows depuis ton téléphone via le même réseau Wi-Fi : trackpad, clics, clavier, commandes multimédia, lanceur d'applications, bureau à distance et transfert de fichiers.

## Installation

1. Installe Python 3.10 ou plus récent sur le PC.
2. Télécharge ou clone ce dépôt sur le PC.
3. Lance `start.bat` (les dépendances sont installées automatiquement).
4. Garde la fenêtre du serveur ouverte. Elle affiche l'adresse locale et un PIN à 4 chiffres.
5. Depuis le téléphone connecté au même Wi-Fi, ouvre l'adresse indiquée et saisis le PIN.

L'appareil est ensuite mémorisé localement dans `trusted.json`. Ce fichier contient des jetons privés : ne le partage pas et ne l'ajoute jamais au dépôt.

## Utilisation

- Zone centrale : déplacer le curseur.
- Un doigt : déplacer le curseur ; deux doigts : faire défiler.
- Bouton central : maintenir puis glisser vers le haut ou le bas pour faire défiler ; un appui simple envoie un clic milieu.
- Menu > Réglages : vitesse du curseur, vitesse de défilement et luminosité de l'écran (si le PC et son écran la prennent en charge).
- Bureau à distance : nécessite `mss` et `Pillow`.

## Lanceur d'applications

Dans l'onglet **Applications** de WiFiMouse, ouvre **Gérer les applis** puis **Détecter**. Le serveur recherche les raccourcis du menu Démarrer Windows et du bureau, y compris les raccourcis créés par Chrome pour ses applications web installées (PWA). Tu peux ajouter les applications souhaitées, les retirer ou les renommer. La liste est enregistrée dans `apps.json`.

Pour détecter une application Chrome, elle doit être installée dans Chrome et disposer d'un raccourci Windows. Si elle n'apparaît pas, ouvre Chrome, vérifie qu'elle est bien installée comme application, puis relance la détection.

## Installer WiFiMouse sans barre d'adresse

Installe WiFiMouse comme **application** depuis le menu d'installation de Chrome, et non comme un simple favori ou raccourci d'onglet. Après l'installation, ferme l'onglet Chrome et ouvre WiFiMouse depuis son icône d'application (écran d'accueil Android ou menu des applications Windows). Le manifeste demande l'affichage autonome, sans barre d'adresse. Si tu ouvres l'adresse directement dans un onglet Chrome, la barre du navigateur reste normale et une page web ne peut pas la masquer elle-même.

## Adresse locale HTTPS et Pixel Android

1. Sur le PC, lance `setup_https.bat` et accepte la demande administrateur. Le script crée une autorité locale, un certificat serveur et associe `wifimouse.local` à l’adresse IP actuelle du PC dans le fichier Windows `hosts`.
2. Dans `certs`, transfère **uniquement** `wifimouse-root-ca.cer` vers ton Pixel 10. Ne transfère jamais `server.pfx` ni `pfx-password.txt` : ils contiennent les éléments privés du serveur.
3. Sur le Pixel : Paramètres → Sécurité et confidentialité → Autres paramètres de sécurité → Chiffrement et identifiants → Installer un certificat → Certificat CA. Sélectionne le fichier `.cer` et confirme.
4. Redémarre WiFiMouse avec `start.bat`, puis ouvre `https://wifimouse.local:8766` dans Chrome. Installe l’application depuis Chrome, puis lance-la depuis son icône.
5. Si le PC change d’adresse IP, relance `setup_https.bat` en administrateur.

Le serveur conserve HTTP sur le port `8765` comme secours. HTTPS utilise le port `8766`. Le nom `.local` est ajouté au fichier `hosts` Windows afin de ne pas dépendre de mDNS. Le Pixel et le PC doivent rester sur le même réseau Wi-Fi. Le certificat racine est propre à cette installation : ne l’installe que sur tes propres appareils.

## Sécurité

WiFi Mouse est conçu pour un réseau local de confiance. Le serveur écoute sur le réseau local pour être joignable depuis le téléphone ; n'expose pas le port 8765 sur Internet et utilise un réseau Wi-Fi protégé. Les appareils appairés sont enregistrés localement dans `trusted.json`, ignoré par Git. Cette mise à jour retire du dépôt les anciens jetons exposés : après installation, chaque téléphone devra être appairé à nouveau avec le nouveau PIN. Après une première installation, seuls les appareils appairés peuvent utiliser les commandes et les API fichiers. Les tentatives PIN sont limitées avec un blocage temporaire par adresse IP.

Le trafic local HTTP/WebSocket n'est pas chiffré : évite les réseaux publics ou partagés.

## Dépendances

Elles sont listées dans `requirements.txt` et installées par `start.bat`.
