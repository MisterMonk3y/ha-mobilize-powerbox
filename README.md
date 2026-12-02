<p align="center">
  <img src="images/logo.png" alt="Mobilize Logo" width="200"/>
</p>

# Mobilize PowerBox - Intégration Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://github.com/custom-components/hacs)
[![GitHub Release](https://img.shields.io/github/release/MisterMonk3y/ha-mobilize-powerbox.svg?style=for-the-badge&color=blue)](https://github.com/MisterMonk3y/ha-mobilize-powerbox/releases)
[![License](https://img.shields.io/github/license/MisterMonk3y/ha-mobilize-powerbox.svg?style=for-the-badge&color=green)](LICENSE)
[![GitHub Activity](https://img.shields.io/github/commit-activity/m/MisterMonk3y/ha-mobilize-powerbox.svg?style=for-the-badge)](https://github.com/MisterMonk3y/ha-mobilize-powerbox/commits/main)

## ℹ️ À Propos de cette Intégration

Cette intégration **officieuse** permet de suivre votre borne de recharge **Mobilize PowerBox** dans Home Assistant.

**Compatible avec :** PowerBox Verso, PowerBox Uno

**Type d'intégration :** Polling local. Le compte Mobilize (cloud) est **optionnel**, uniquement pour le planning de charge

## ⚠️ Avertissement Général

**Cette intégration n'est pas officiellement supportée par Mobilize/Renault**, et son utilisation pourrait avoir des conséquences inattendues.

Veuillez noter que je développe cette intégration du mieux que je peux, mais **je ne peux donner aucune garantie**. Utilisez cette intégration **à vos propres risques** !

_Je ne suis en aucun cas affilié à Mobilize ou Renault Group._

## 🎉 Fonctionnalités

- ✅ **Configuration via l'interface graphique** (Config Flow)
- ✅ **Aucun mot de passe en clair** dans les fichiers
- ✅ **Support multilingue** (FR/EN)
- ✅ **Prête pour HACS**
- ✅ **36 entités** dont état du branchement, mesures temps réel, V2G et TiC
- ✅ **Diagnostics intégrés** pour le debug
- ✅ **Options de reconfiguration** sans réinstaller
- ✅ **API locale** pour toutes les mesures (aucune connexion cloud nécessaire)
- 🗓️ **Planning de charge** lu et modifié via votre compte Mobilize (optionnel), recalé automatiquement aux changements d'heure

### État de la Borne et du Branchement (toutes les 60s)
- 🔌 Câble branché / véhicule connecté
- ⚡ En charge
- 🔒 Prise verrouillée
- 🚦 État de charge, processus de charge (ex : attente d'autorisation), session, disponibilité

### Mesures en Temps Réel (toutes les 30s)
- 🔌 Courant de charge (A)
- ⚡ Tension (V)
- 💡 Puissance instantanée (W)
- 🔋 Énergie de la session (kWh)
- 📊 Énergie totale de la borne (kWh)
- 🔁 Puissance réactive / apparente réseau, facteur de puissance
- ⬆️ Énergie injectée totale (V2G / surplus)

### Téléinformation Client (TiC/Linky)
- 📡 Courant phase A
- ⚡ Puissance apparente
- 🏠 Puissance active du foyer (W), pour le tableau de bord Énergie

### Configuration
- ⚙️ Courant maximum autorisé
- 🏠 Limite puissance foyer
- 🔄 Mode gestion dynamique (Off/TiC/SiteConsumption)
- 🚗 Mode de charge (FreeAccess/OCPP)
- 🌍 Pays et type d'installation
- 🔋 Contrat V2G, profil / topologie réseau
- 🛑 Arrêt d'urgence, courant max hors ligne, déséquilibre de phases
- 📐 Puissance de conception
---

## 📦 Installation

### Installation Rapide via HACS
Cliquez sur le bouton ci-dessous pour ajouter automatiquement le dépôt dans HACS :

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MisterMonk3y&repository=ha-mobilize-powerbox&category=integration)

### Méthode 1 : HACS (Recommandée)

1. Ouvrez **HACS** dans Home Assistant
2. Allez dans **Intégrations**
3. Cliquez sur les **3 points** en haut à droite → **Dépôts personnalisés**
4. Ajoutez : `https://github.com/MisterMonk3y/ha-mobilize-powerbox`
5. Catégorie : **Integration**
6. Cherchez "**Mobilize PowerBox**" et cliquez sur **Télécharger**
7. **Redémarrez Home Assistant**

### Méthode 2 : Manuelle

1. Téléchargez la [dernière version](https://github.com/MisterMonk3y/ha-mobilize-powerbox/releases)
2. Extrayez et copiez le dossier `custom_components/mobilize_powerbox` dans `/config/custom_components/`
3. **Redémarrez Home Assistant**

---

## ⚙️ Configuration

### Configuration Rapide
Cliquez sur le bouton ci-dessous pour démarrer la configuration automatiquement :

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mobilize_powerbox)

### Configuration Manuelle

1. Allez dans **Configuration** → **Appareils et Services**
2. Cliquez sur **+ Ajouter une intégration**
3. Cherchez "**Mobilize PowerBox**"
4. Renseignez les informations :

| Champ | Description | Exemple |
|-------|-------------|---------|
| **Adresse IP** | IP locale de votre PowerBox | `192.168.1.50` |
| **Nom d'utilisateur** | Utilisateur interface web | `installer` |
| **Mot de passe** | Mot de passe interface | `votre_mdp` |
| **Nom** | Nom personnalisé (optionnel) | `PowerBox Garage` |
| **Vérifier SSL** | Laissez **décoché** | ❌ |

5. Cliquez sur **Soumettre**
6. Choisissez **Terminer sans compte Mobilize**, ou **Ajouter un compte Mobilize** pour gérer le planning de charge (voir [Planning de Charge](#️-planning-de-charge-compte-mobilize-optionnel))

### 🔍 Comment Trouver l'Adresse IP de votre PowerBox ?

**Méthode 1 : Via votre Box Internet** (recommandé)
1. Connectez-vous à votre box (Freebox, Livebox, etc.)
2. Allez dans "Équipements" ou "Périphériques réseau"
3. Cherchez "PowerBox", "Mobilize" ou "IoTecha"
4. Notez l'adresse IP (ex: `192.168.1.50`)

**Méthode 2 : Scanner réseau**
- Utilisez **Fing** (Android/iOS) ou **Advanced IP Scanner** (Windows)
- Scannez votre réseau local
- Cherchez un appareil "IoTecha" ou "PowerBox"

💡 **L'IP commence généralement par** : `192.168.0.x` ou `192.168.1.x`

---

## 📊 Capteurs Créés

L'intégration crée automatiquement **36 entités**, plus le capteur de planning si un compte Mobilize est configuré :

### État de la Borne
- `binary_sensor.powerbox_cable_branche` - Câble branché dans la prise
- `binary_sensor.powerbox_vehicule_connecte` - Véhicule détecté (pilote en B/C)
- `binary_sensor.powerbox_en_charge` - Charge en cours
- `binary_sensor.powerbox_prise_verrouillee` - Câble verrouillé dans la prise
- `sensor.powerbox_etat_de_charge` - Charging / NoCharging / SuspendedEV / SuspendedEVSE…
- `sensor.powerbox_processus_de_charge` - Authorization / NoCommunication…
- `sensor.powerbox_session` - État de la session
- `sensor.powerbox_disponibilite` - Disponibilité de la borne
- `sensor.powerbox_fonctionnement`, `sensor.powerbox_etat_pilote`, `sensor.powerbox_type_de_cable`, `sensor.powerbox_pwm_pilote` - Diagnostic
- `sensor.powerbox_memoire_disponible` (Mio), `sensor.powerbox_charge_cpu` (%) - Santé système de la borne (diagnostic)

### Mesures Temps Réel
- `sensor.powerbox_courant` - Courant de charge (A)
- `sensor.powerbox_tension` - Tension (V)
- `sensor.powerbox_puissance` - Puissance (W)
- `sensor.powerbox_energie_session` - Énergie session (kWh)
- `sensor.powerbox_energie_totale` - Énergie totale borne (kWh)
- `sensor.powerbox_puissance_reactive` - Puissance réactive (var)
- `sensor.powerbox_puissance_apparente_reseau` - Puissance apparente réseau (VA)
- `sensor.powerbox_facteur_de_puissance` - Facteur de puissance
- `sensor.powerbox_energie_injectee_totale` - Énergie injectée (kWh)

### Téléinformation (TiC)
- `sensor.powerbox_courant_tic` - Courant Linky phase A (A)
- `sensor.powerbox_puissance_tic` - Puissance Linky (VA)
- `sensor.powerbox_puissance_active_foyer` - Puissance active du foyer (W). Exacte en mode SiteConsumption (P = √(S² − Q²) par phase) ; en mode TiC, la borne ne remonte pas la puissance réactive : la valeur reprend la puissance apparente (attribut `estimated: true`)

### Configuration
- `sensor.powerbox_courant_maximum` - Courant max configuré
- `sensor.powerbox_limite_puissance_foyer` - Limite puissance
- `sensor.powerbox_mode_gestion_dynamique` - Mode délestage
- `sensor.powerbox_mode_de_charge` - Mode charge
- `sensor.powerbox_pays` - Pays configuré
- `sensor.powerbox_type_d_installation` - Type installation
- `sensor.powerbox_contrat_v2g` - Contrat V2G
- `sensor.powerbox_profil_reseau` - Profil réseau
- `sensor.powerbox_arret_d_urgence` - Arrêt d'urgence
- `sensor.powerbox_topologie_reseau` - Topologie réseau
- `sensor.powerbox_puissance_de_conception` - Puissance de conception
- `sensor.powerbox_courant_max_hors_ligne` - Courant max hors ligne
- `sensor.powerbox_desequilibre_de_phases` - Déséquilibre de phases

### Planning de Charge (compte Mobilize)
- `sensor.powerbox_charge_schedule` - Plages de charge programmées, en heure locale

---

## 🔋 Tableau de Bord Énergétique

Le capteur **`sensor.powerbox_energie_totale`** est **100% compatible** avec le tableau de bord énergétique de Home Assistant !

Le capteur **`sensor.powerbox_energie_injectee_totale`** peut être utilisé comme source d'énergie **retournée au réseau** (V2G / surplus).

### Configuration Rapide

[![Open your Home Assistant instance and show your energy configuration panel.](https://my.home-assistant.io/badges/config_energy.svg)](https://my.home-assistant.io/redirect/config_energy/)

### Configuration Manuelle

1. **Configuration** → **Tableaux de bord** → **Énergie**
2. Cliquez sur **Ajouter une consommation**
3. Section **"Consommation individuelle de l'appareil"**
4. Sélectionnez : **`sensor.powerbox_energie_totale`**
5. **Enregistrer**

Home Assistant calculera automatiquement :
- ✅ Consommation journalière / mensuelle / annuelle
- ✅ Graphiques d'évolution temporelle
- ✅ Coûts énergétiques (si tarif configuré)
- ✅ Comparaisons périodiques

💡 **Le capteur utilise le type `total_increasing`** - Home Assistant gère automatiquement les différences pour calculer les consommations périodiques.

---

## 🗓️ Planning de Charge (compte Mobilize, optionnel)

L'API locale de la borne n'expose pas le planning de charge : il est enregistré dans le **cloud Mobilize**, celui de l'appli **My PowerBox**. En ajoutant votre compte Mobilize, Home Assistant peut **lire** ce planning et le **modifier**.

Sans compte Mobilize, l'intégration fonctionne exactement comme avant, en local uniquement.

### ⚠️ API cloud non officielle

Cette partie repose sur l'API de l'appli My PowerBox, observée et non documentée par Mobilize. Une mise à jour de l'appli peut la casser : le planning déjà enregistré continue alors de s'appliquer, et les entités locales ne sont pas touchées. Utilisez-la avec **votre propre compte**, pour un usage personnel.

### Pourquoi c'est utile

Le cloud stocke les heures du planning en **UTC** et l'appli ne les recale pas au changement d'heure : deux fois par an, vos plages se décalent d'une heure. Le service de l'intégration convertit vos heures locales avec le décalage du jour ; appelé chaque jour par une automatisation, il corrige ce décalage tout seul.

### Ajouter le compte Mobilize

Vous pouvez l'ajouter à la création de l'intégration (après la connexion à la borne, choisissez **Ajouter un compte Mobilize**) ou plus tard : **Appareils et Services** → **Mobilize PowerBox** → **Configurer** → **Compte Mobilize : ajouter ou reconnecter**.

1. Choisissez **E-mail et mot de passe (recommandé)**.
2. Saisissez l'**e-mail** et le **mot de passe** de votre compte **Renault ID**, ceux de l'appli My PowerBox.
3. Validez. Si votre compte a plusieurs bornes, choisissez la vôtre.

C'est tout. Le mot de passe sert uniquement à la connexion : il n'est **pas enregistré**. Home Assistant garde ensuite la session et la renouvelle tout seul. Si elle expire un jour, une notification **Réauthentification requise** apparaît : saisissez de nouveau votre mot de passe.

#### Méthode avancée : connexion par navigateur

À utiliser seulement si la connexion par e-mail et mot de passe affiche « Renault ID demande une vérification supplémentaire » (par exemple pour un compte créé avec Google ou Apple, ou si Renault exige un code de validation). Choisissez alors **Connexion par navigateur (avancé)**.

La page de connexion se termine sur une adresse `powerbox:/?code=…`, normalement destinée à l'appli : le navigateur ne sait pas l'ouvrir et reste sur une page blanche. Il faut la récupérer à la main :

1. **Ouvrez le lien de connexion** affiché par Home Assistant dans un nouvel onglet de votre navigateur d'ordinateur (Chrome, Edge ou Firefox).
2. **Avant de vous connecter**, ouvrez les outils de développement (**F12**) : onglet **Réseau** (Network), cochez **Conserver le journal** (Preserve log), tapez `continue` dans le filtre.
3. **Connectez-vous**, puis saisissez le **code de validation** reçu par e-mail si on vous le demande.
4. La page devient blanche : c'est normal. Cliquez sur la requête **`authorize/continue`** (statut **302**).
5. Dans **En-têtes** (Headers) → **En-têtes de réponse**, copiez la valeur de **Location** (`powerbox:/?code=st2.s.AtLt…&state=…`).
6. **Collez-la** dans le champ de Home Assistant et validez.

💡 **Astuces**

- Le lien et le code ne servent **qu'une fois** et expirent vite : en cas d'erreur, Home Assistant affiche un nouveau lien, recommencez à l'étape 1.
- Si vous êtes déjà connecté à Renault ID dans ce navigateur, la page passe directement à l'étape 4, sans mot de passe.

ℹ️ **À noter**

L'intégration fournit les identifiants publics de l'appli My PowerBox (les mêmes pour tous les utilisateurs, inutiles sans votre compte). Si l'appli les change, **Configurer** → **Clés de l'appli My PowerBox (avancé)** permet de les remplacer sans attendre une mise à jour. Laissez ces champs vides dans le cas normal.

### Capteur

`sensor.powerbox_charge_schedule` (**PowerBox Planning de charge**) affiche les plages en heure locale, par exemple `01:04-07:04, 15:04-17:04`, ou `Désactivé` si la charge programmée est coupée. Il est mis à jour toutes les heures.

| Attribut | Contenu |
|----------|---------|
| `slots` | Plages en heure locale, avec le décalage du jour |
| `slots_utc` | Plages telles qu'enregistrées dans le cloud (UTC) |
| `smart_charge` | Charge programmée activée ou non |
| `soc_min_level` | Seuil minimal de charge |
| `eco_mode_dates` | Valeur brute du cloud |

### Service `mobilize_powerbox.set_charge_schedule`

Remplace **tout** le planning quotidien par les plages données, en heure locale (Europe/Paris).

```yaml
action: mobilize_powerbox.set_charge_schedule
data:
  device_id: <id de la PowerBox>
  slots:
    - {start: "01:04", end: "07:04"}
    - {start: "15:04", end: "17:04"}
```

- Les heures sont converties en UTC avec le décalage du jour (une plage d'été à 01:34 devient 23:34 UTC la veille).
- **Rien n'est écrit** si le cloud a déjà ce planning. Après une écriture, le planning est **relu** pour vérification.
- Une plage mal formée ou qui en chevauche une autre est refusée avec un message d'erreur.
- Une plage peut passer minuit (`22:30` → `06:30`).
- Le service renvoie `written` (écriture faite ou non), `slots`, `dates` (valeur envoyée) et `cloud_dates` (valeur relue).

#### Exemple : heures creuses recalées chaque nuit

```yaml
alias: PowerBox - planning heures creuses
triggers:
  - trigger: homeassistant
    event: start
  - trigger: time
    at: "00:30:00"
actions:
  - action: mobilize_powerbox.set_charge_schedule
    data:
      device_id: <id de la PowerBox>
      slots:
        - {start: "01:04", end: "07:04"}
        - {start: "15:04", end: "17:04"}
mode: queued
```

Comme rien n'est écrit quand le planning est déjà bon, cette automatisation ne fait qu'une lecture par jour et une écriture aux changements d'heure.

---

## 🎨 Exemples d'Utilisation

### Dashboard Lovelace

```yaml
type: vertical-stack
cards:
  - type: entities
    title: ⚡ Charge en Cours
    entities:
      - sensor.powerbox_puissance
      - sensor.powerbox_courant
      - sensor.powerbox_energie_session
  
  - type: gauge
    entity: sensor.powerbox_puissance
    min: 0
    max: 7400
    name: Puissance
    
  - type: history-graph
    title: Historique 24h
    hours_to_show: 24
    entities:
      - sensor.powerbox_puissance
      - sensor.powerbox_courant
```

### Automatisation

```yaml
automation:
  - alias: "Notification début charge"
    trigger:
      - platform: numeric_state
        entity_id: sensor.powerbox_puissance
        above: 500
    action:
      - service: notify.mobile_app
        data:
          message: "Charge démarrée : {{ states('sensor.powerbox_puissance') }}W"
```

---

## 🔧 Dépannage

### La borne n'est pas détectée

1. Vérifiez que l'IP est correcte : `ping 192.168.0.40`
2. Vérifiez les identifiants (nom d'utilisateur : `installer`)
3. Assurez-vous que "Vérifier SSL" est décoché

### Les capteurs restent à 0

C'est normal si **aucune voiture n'est en charge**. Les valeurs s'actualiseront dès qu'une charge démarre.

### Erreur "Cannot connect"

- Vérifiez l'adresse IP de la borne
- Testez : `ping 192.168.0.40`
- Assurez-vous que "Vérifier SSL" est décoché

### Erreur "Invalid credentials"

- Vérifiez le mot de passe (sensible à la casse)
- Nom d'utilisateur par défaut : `installer`

### Capteurs indisponibles / interface web de la borne bloquée

L'API locale de certaines bornes se bloque de temps en temps : la charge continue, mais l'interface web ne répond plus jusqu'au redémarrage de la borne.

- L'intégration réessaie automatiquement et ralentit ses requêtes si la borne est instable.
- Après **5 minutes** sans réponse (30 minutes pour la configuration), les capteurs passent **indisponibles** au lieu d'afficher des valeurs figées.
- Un capteur PowerBox `indisponible` depuis plus de 15 minutes signifie en général qu'il faut **redémarrer la borne**.

### Planning de charge : « E-mail ou mot de passe incorrect »

Vérifiez vos identifiants en vous connectant à l'appli My PowerBox. Le mot de passe est sensible à la casse.

### Planning de charge : « Renault ID demande une vérification supplémentaire »

Renault ID exige une étape que seul un navigateur peut faire (code de validation, nouvelles conditions d'utilisation, compte Google ou Apple…). Connectez-vous une fois dans l'appli My PowerBox puis réessayez, ou utilisez la [connexion par navigateur](#méthode-avancée--connexion-par-navigateur).

### Planning de charge : « Réauthentification requise »

La session Mobilize a expiré ou a été révoquée. Cliquez sur la notification et reconnectez-vous avec votre e-mail et votre mot de passe. Les entités locales continuent de fonctionner pendant ce temps.

### Planning de charge : connexion par navigateur bloquée

- Si la page reste sur « Chargement en cours », vérifiez qu'un bloqueur de publicités ne bloque pas la page Renault ID.
- Le code `powerbox:/?code=…` expire en quelques minutes et ne sert qu'une fois : recommencez avec le nouveau lien affiché par Home Assistant.

### Planning de charge : le service ne change rien

Le service renvoie `written: false` quand le cloud a déjà ce planning : c'est normal. Dans l'appli My PowerBox, fermez et rouvrez l'écran des programmes pour voir un changement fait depuis Home Assistant.

---

## ⚙️ Options et Diagnostics

### Modifier la Configuration

Vous pouvez reconfigurer l'intégration sans la désinstaller :

1. **Configuration** → **Appareils et Services**
2. Cliquez sur **Mobilize PowerBox Verso**
3. Cliquez sur **Configurer**, puis choisissez :
   - **Identifiants de la borne** : modifiez le compte, le mot de passe (laisser vide pour le garder) ou l'option SSL ; la connexion est testée avant l'enregistrement
   - **Compte Mobilize : ajouter ou reconnecter** : connexion par e-mail et mot de passe Renault ID pour le planning de charge (voir [Planning de Charge](#️-planning-de-charge-compte-mobilize-optionnel))
   - **Clés de l'appli My PowerBox (avancé)** : à utiliser seulement si l'appli a changé ses identifiants
   - **Retirer le compte Mobilize** : l'intégration redevient purement locale ; le planning déjà enregistré continue de s'appliquer

Les diagnostics masquent les jetons et l'identifiant de borne du compte Mobilize.

### Diagnostics

Pour faciliter le debug, l'intégration fournit des diagnostics détaillés :

1. **Configuration** → **Appareils et Services**
2. Cliquez sur **Mobilize PowerBox Verso**
3. Cliquez sur **Télécharger les diagnostics**
4. Un fichier JSON sera généré avec toutes les informations (identifiants masqués)

Ces diagnostics sont utiles pour signaler un problème sur GitHub.

---

## 🌐 API Utilisée

### API locale de la PowerBox (toutes les mesures)

- `POST /v1.0/auth` - Authentification JWT
- `GET /v1.0/meters` - Mesures temps réel (compteurs)
- `GET /v1.0/configs` - Configuration système
- `GET /v1.0/status/chargingmodule`, `/status/custominfo`, `/status/sys_state` - État de la borne, du câble et santé système

Sans compte Mobilize, **tout reste local** : aucune donnée ne quitte votre réseau.

### Cloud Mobilize (uniquement si vous ajoutez un compte Mobilize)

- **Renault ID** : connexion à votre compte, une seule fois (le mot de passe n'est pas enregistré)
- **Firebase** (Google) : session de l'appli My PowerBox, renouvelée automatiquement
- **Lecture du planning** : une fois par heure
- **Écriture du planning** : uniquement quand vous appelez le service `set_charge_schedule`, et seulement si le planning change

Ce sont les mêmes services que ceux utilisés par l'appli My PowerBox.

---

## 🤝 Contribution

Les contributions sont les bienvenues ! Consultez [CONTRIBUTING.md](CONTRIBUTING.md) pour plus de détails.

1. **Fork** le projet
2. Créez une **branche** (`git checkout -b feature/amelioration`)
3. **Commit** vos changements (`git commit -am 'feat: ajout fonctionnalité'`)
4. **Push** vers votre fork (`git push origin feature/amelioration`)
5. Créez une **Pull Request**

---

## 📝 Changelog

Voir [CHANGELOG.md](CHANGELOG.md) pour l'historique complet des versions.

### v1.8.0 (2026-12-02) - 🗓️ Planning de charge via le compte Mobilize
- ✅ Compte Mobilize optionnel : connexion par e-mail et mot de passe Renault ID, réauthentification
- ✅ Capteur `sensor.powerbox_charge_schedule`
- ✅ Service `mobilize_powerbox.set_charge_schedule`, recalé sur l'heure locale

### v1.7.0 (2026-11-02) - 🛡️ Blocages de l'API et connexion unique
- ✅ Capteurs indisponibles après 5 minutes sans réponse au lieu de valeurs figées
- ✅ Une seule connexion HTTPS pour tous les endpoints
- ✅ Mémoire disponible et charge CPU de la borne (diagnostic)

### v1.6.0 (2026-11-02) - 🏠 Puissance active du foyer
- ✅ Capteur pour le tableau de bord Énergie
- ✅ Bouton **Configurer** corrigé

### v1.5.0 / v1.5.1 (2026-10-28) - 🔌 État de la borne et du branchement
- ✅ Câble branché, véhicule connecté, en charge, prise verrouillée, état de charge…
- ✅ Mode SiteConsumption (pince) pris en charge

---

## 📄 Licence

Ce projet est sous licence **Apache 2.0** - voir le fichier [LICENSE](LICENSE) pour plus de détails.

---

## 🙏 Remerciements

- **[Communauté Home Assistant HACF](https://forum.hacf.fr/t/interfacer-home-assistant-avec-la-borne-mobilize-powerbox-uno/56726)** - Pour le support et les idées
- **[@audrenfr-rgb](https://github.com/audrenfr-rgb)** - Proposition de capteurs additionnels ([#1](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues/1))
- **Contributeurs** - Pour les améliorations et corrections
- **Utilisateurs testeurs** - Pour les retours et suggestions
- **Mobilize** - Pour avoir créé la PowerBox ⚡

---

## ⭐ Support du Projet

Si cette intégration vous est utile, vous pouvez me soutenir de plusieurs façons :

- ⭐ **Star le projet** sur GitHub
- 🐛 **Signaler des bugs** ou proposer des fonctionnalités
- 🔄 **Partager** l'intégration avec d'autres utilisateurs
- 📖 **Améliorer la documentation**
- 💬 **Répondre aux questions** d'autres utilisateurs

**Merci à tous ceux qui contribuent au projet ! 💚**
