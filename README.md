# SkyRadar24 — Tracker de vol léger style Flightradar24 pour MSFS 2020 / 2024

**SkyRadar24** est un tracker de vol Windows ultra-léger conçu pour remplacer les clients lourds pendant vos vols Microsoft Flight Simulator 2020 & 2024 :
- **Empreinte minimale** : 1 seul processus natif (`~230 Mo` de RAM privée), carte Leaflet 2D sans WebGL lourd et mode Zéro VRAM activé par défaut.
- **Zéro clé API requise** : télémétrie SimConnect native + OFP SimBrief + météo NOAA (`AviationWeather` & `TGFTP`) + fonds de carte style Flightradar24 étalonnés et mis en cache localement.
- **Tracé dégradé par altitude** : Blanc (sol/roulage) → Jaune (décollage) → Vert → Cyan → Bleu → Violet (`FL380+`), sans points parasites et fluide au zoom.
- **Météo aéroports (METAR & TAF)** : fiche Flightradar24 cliquable sur le Départ, l'Arrivée ou n'importe quel aéroport mondial (29 306 aéroports OACI/IATA embarqués).
- **Mode arrière-plan (Zone de notification) & Replay** : réduit dans le tray Windows comme Volanta tout en enregistrant 100 % du vol, avec clôture/archivage en fin de vol et mode **Replay** type Flightradar24 (`×1` à `×120`).
- **Compagnon Wi-Fi LAN (Téléphone / Tablette)** : accessible directement depuis votre navigateur mobile sur le réseau local sans aucune application à installer ni impact perceptible sur les FPS/RAM du PC.

---

## Accès téléphone / tablette sur votre Wi-Fi local

1. Lancez **SkyRadar24** sur le PC MSFS (même réduit dans la zone de notification en arrière-plan).
2. Ouvrez **⚙ Régl.** en bas à droite sur le PC pour copier le lien exact affiché (par exemple `http://192.168.1.15:17424/`), ou saisissez directement cette adresse dans Safari / Chrome sur votre téléphone connecté au **même Wi-Fi**.
3. *(Optionnel)* Utilisez **« Sur l'écran d'accueil »** (iOS/Android) pour ouvrir SkyRadar24 en plein écran comme une vraie application mobile, avec tiroir inférieur rétractable (`▾`).

> **Zéro perte de performance & sécurité LAN :**
> - Le serveur PC partage un snapshot mis en cache (`1 Hz`) et n'envoie au téléphone que les **nouveaux points GPS** (`delta`) — soit environ ~400 octets/s et pratiquement **0 % de CPU/RAM supplémentaire**.
> - Pour éviter toute fausse manipulation depuis un appareil externe, les visiteurs Wi-Fi sont en **lecture seule** (la clôture de vol, les réglages PC et la réinitialisation restent réservés au PC ; chaque appareil conserve ses propres réglages locaux de carte).
> - Cette option est activable/désactivable dans **⚙ Régl. → Partager sur mon Wi-Fi local (téléphone / tablette)**.

> **Si le téléphone n'arrive pas à charger la page (Pare-feu Windows) :**
> 1. Lors du premier lancement, acceptez la fenêtre **Sécurité Windows → Autoriser l'accès** pour `SkyRadar24.exe`.
> 2. Ou passez votre profil Wi-Fi Windows en **Réseau privé** (*Paramètres Windows → Réseau et Internet → Wi-Fi → Propriétés → Privé*), puis autorisez le port TCP `17424` si besoin en PowerShell Administrateur :
>    ```powershell
>    New-NetFirewallRule -DisplayName "SkyRadar24 LAN Wi-Fi" -Direction Inbound -Protocol TCP -LocalPort 17424 -Action Allow -Profile Any
>    ```

---

## Procédure recommandée pour chaque vol

### 1. Préparer votre plan de vol (SimBrief)
1. Générez votre OFP comme d'habitude sur **SimBrief**.
2. Vérifiez une seule fois que votre **SimBrief Pilot ID** (ou nom d'utilisateur) est renseigné dans **⚙ Régl.** en bas à droite de SkyRadar24.

### 2. Lancement et arrêt automatiques avec MSFS 2024
- **Un seul lancement pour tout (`.exe` + carte web HTML)** : SkyRadar24 est inscrit dans le fichier `exe.xml` de MSFS 2024 (`%APPDATA%\Microsoft Flight Simulator 2024\exe.xml`). Dès que vous lancez MSFS 2024, `SkyRadar24.exe` démarre automatiquement en tâche de fond (fenêtre réduite dans la barre des tâches) : il lance **à la fois** l'application PC et le serveur web HTML (`http://127.0.0.1:17424/` et `http://192.168.1.15:17424/` pour votre téléphone). Quand vous **fermez MSFS 2024**, SkyRadar24 sauvegarde et se ferme aussi automatiquement au bout de quelques secondes !
- **Lancement manuel (Replay / météo hors-simu)** : tant que MSFS est éteint, vous pouvez double-cliquer à tout moment sur `SkyRadar24.exe` : il reste alors en carte seule (`EN ATTENTE DE MSFS`, sans afficher d'ancien vol) et vous laisse consulter vos **Replays** ou les **METAR/TAF**.

### 3. Pendant le vol — Passer en arrière-plan sans perte de tracé
- Cliquez sur **`✕`** (en haut à droite de la fenêtre) pour **réduire SkyRadar24 dans la zone de notification Windows** (icône radar à côté de l'horloge).
- L'enregistrement télémétrique (position 1 Hz, altitude, vitesse, horaires, sauvegarde de sécurité `active_flight.json` toutes les 8 s) continue en arrière-plan tout en mettant l'affichage graphique en pause.
- Double-cliquez sur l'icône radar dans la zone de notification à tout moment pour rouvrir la carte : **toute la route parcourue en arrière-plan s'affiche instantanément**.
- Cliquez sur **🎯 Avion** pour recadrer/verrouiller le suivi, sur **🗺 Route** pour voir Départ → Avion → Arrivée, ou sur un aéroport pour consulter **METAR / TAF** en direct.

### 4. Fin de vol — Clôturer et archiver le vol
1. À tout moment (posé, au parking ou pour couper la session), cliquez sur le bouton vert **`✓ Clôturer le vol`** en haut à droite (ou **`✓ Clôturer & Archiver ce vol`** en bas de la fiche vol, ou l'icône **`✓`**). Une bannière verte **`✓ Clôturer & Archiver`** apparaît également automatiquement après l'atterrissage.
2. Le vol complet (tracé, altitudes, vitesses, horaires, statistiques) est compressé et archivé dans `%LOCALAPPDATA%\SkyRadar24\history\`, puis la carte s'efface complètement (ni avion ni route affichés) et repasse proprement en **`EN ATTENTE DE MSFS`** jusqu'au prochain vol (nouvel OFP SimBrief, roulage/décollage ou reconnexion).

### 5. Rejouer un vol (Mode Replay Flightradar24)
1. Cliquez sur **`⟲ Replay / Vols`** dans la barre supérieure.
2. Choisissez soit **le vol en cours**, soit n'importe quel **vol clôturé** de votre historique et cliquez sur **`▶ Replay`**.
3. Utilisez la barre de lecture en bas (Play/Pause, vitesse **`×1` à `×120`**, curseur temporel) pour revoir toute la trajectoire, le dégradé d'altitude et les paramètres instant par instant.
4. Cliquez sur **`Direct ✕`** pour revenir au suivi en direct.

### 6. Enchaîner avec un nouveau vol (sans redémarrer MSFS ni SkyRadar24)
1. Clôturez le vol terminé avec **`✓ Clôturer & Archiver`**.
2. Générez votre nouvel OFP sur SimBrief.
3. Cliquez sur **`SimBrief`** dans la barre haute de SkyRadar24 (ou patientez ~75 s pour la synchronisation auto).
4. Lancez votre nouveau vol dans MSFS 2024 : le suivi, l'heure de décollage (`ACTUAL`), le chrono et le nouveau tracé démarrent proprement à zéro !

> **Pour quitter définitivement le programme** : clic droit sur l'icône SkyRadar24 dans la zone de notification Windows → **`Quitter SkyRadar24`**.

---

## Où sont stockées vos données locales ?
- Configuration : `%LOCALAPPDATA%\SkyRadar24\config.json`
- Session de vol active (reprise automatique en cas de coupure) : `%LOCALAPPDATA%\SkyRadar24\active_flight.json`
- Historique des vols clôturés : `%LOCALAPPDATA%\SkyRadar24\history\`
- Cache local des tuiles de carte (plafonné à ~240 Mo) : `%LOCALAPPDATA%\SkyRadar24\tile_cache\`

---

## Développement & Compilation depuis les sources

```bash
pip install -r requirements.txt
python main.py
```

Compilation en exécutable Windows autonome (`dist/SkyRadar24/SkyRadar24.exe`) :
```bash
pyinstaller --noconfirm --clean SkyRadar24.spec
```

> **Note SimConnect :** La version compilée sur Windows embarque la DLL SimConnect nécessaire ; en mode sources (`python main.py`), SkyRadar24 détecte automatiquement `SimConnect.dll` depuis le SDK MSFS 2024 ou `MSFS_AutoFPS`.
