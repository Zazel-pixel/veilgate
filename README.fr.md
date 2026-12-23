# veilgate

**Utiliser Claude sur des fichiers et des messages qui contiennent des données personnelles,
sans lui envoyer ces données.**

[Read in English](README.md)

[![ci](https://github.com/Zazel-pixel/veilgate/actions/workflows/ci.yml/badge.svg)](https://github.com/Zazel-pixel/veilgate/actions/workflows/ci.yml)
[![licence : Apache 2.0](https://img.shields.io/badge/licence-Apache_2.0-blue.svg)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/flow-dark.fr.svg">
  <img alt="Vous écrivez un vrai nom. veilgate, sur votre ordinateur, le remplace par une étiquette. Claude ne lit que l'étiquette. La réponse et vos fichiers retrouvent le vrai nom." src="docs/img/flow-light.fr.svg">
</picture>

veilgate tourne sur votre ordinateur. Avant qu'un message ou un fichier arrive à Claude, il
remplace les noms, adresses e-mail, téléphones, IBAN, adresses postales, numéros de sécurité
sociale et SIRET par des étiquettes. Claude travaille avec les étiquettes. Les vraies valeurs
reviennent sur votre écran et dans les fichiers que Claude écrit.

```console
$ echo "Rappelle Marie Lefèvre au 06 12 34 56 78, marie.lefevre@orange.fr." | veilgate mask
Rappelle <PERSON_1> au <PHONE_1>, <EMAIL_1>.
```

La détection est réglée pour le français et se fait sur place, sans service extérieur. Elle
laisse passer certaines valeurs, surtout des noms : [voyez combien](#ce-qui-passe-quand-même)
avant de vous y fier.

## Installer

Aucune de ces façons ne demande de droits d'administrateur.

### Sous Windows : l'installateur

1. Téléchargez `veilgate-setup-<version>-windows.exe` depuis la
   [dernière version](https://github.com/Zazel-pixel/veilgate/releases/latest).
2. Ouvrez-le. L'installateur n'est pas signé, donc Windows affiche un avertissement : cliquez
   sur **Informations complémentaires**, puis **Exécuter quand même**.
3. Laissez cochée la case « Démarrer veilgate à l'ouverture de session ».
4. Fermez Claude Code, rouvrez-le et tapez `/veil` : il doit dire que le mode privé est actif.

Un bouclier apparaît près de l'horloge : bleu quand veilgate protège, gris sinon. Windows 11 le
range d'abord derrière la flèche **^**. Pour désinstaller : *Paramètres → Applications →
veilgate → Désinstaller*.

### Windows, macOS ou Linux : demander à Claude Code

Ouvrez Claude Code et collez ceci :

> Lis https://github.com/Zazel-pixel/veilgate/blob/main/docs/INSTALL-WITH-CLAUDE.md et
> installe veilgate sur cet ordinateur en suivant ce guide. Explique-moi chaque étape en
> français et demande-moi avant de modifier un réglage.

Claude vérifie les outils nécessaires, télécharge veilgate, vous montre ce qui va changer,
puis contrôle le résultat. À la fin, **fermez Claude Code et rouvrez-le** : la session déjà
ouverte peut refuser vos messages, parce qu'elle a démarré avant l'installation.

Cela marche dans Claude Code, qui peut lancer des commandes sur votre ordinateur, et pas dans
une simple conversation sur claude.ai.

### À la main

1. Installez [Git](https://git-scm.com/downloads) et
   [uv](https://docs.astral.sh/uv/getting-started/installation/). Sous Windows, dans
   PowerShell :

   ```powershell
   winget install --id Git.Git -e
   winget install --id astral-sh.uv -e
   ```

   Fermez puis rouvrez le terminal. Python n'est pas nécessaire, uv s'en charge.

2. Téléchargez veilgate. La dernière commande peut prendre plusieurs minutes.

   ```bash
   git clone https://github.com/Zazel-pixel/veilgate
   cd veilgate
   uv sync --all-extras
   ```

3. Regardez ce qui va changer, puis installez :

   ```bash
   uv run veilgate setup --dry-run --no-claude-desktop
   uv run veilgate setup --no-claude-desktop
   uv run veilgate start
   ```

4. Vérifiez. Aucune ligne ne doit commencer par `[fail]` ; sinon, elle dit quoi faire.

   ```bash
   uv run veilgate doctor
   ```

5. Fermez Claude Code, rouvrez-le et tapez `/veil` : il doit dire que le mode privé est actif.

Gardez le dossier `veilgate` : le programme tourne depuis cet endroit.

### Si quelque chose ne va pas

- **Claude Code dit que le module veilgate ne tourne pas.** Rien n'a été envoyé. Redémarrez
  Claude Code. Si cela continue, cliquez sur le bouclier, puis **Vérifier l'installation**, ou
  lancez `uv run veilgate doctor` dans le dossier `veilgate`.
- **Pour désinstaller une installation à la main ou par Claude**, dans le dossier `veilgate`, lancez `uv run veilgate stop`, puis
  `uv run veilgate setup --remove`. Supprimez le dossier **après** seulement : sans cela,
  Claude Code bloquerait tous vos messages.

Pour une entreprise (installation silencieuse, réglages imposés, liste de clients), voir
[docs/INSTALL.md](docs/INSTALL.md), en anglais.

## Où ça marche

| Vous utilisez | Ce que fait veilgate | Essayé jusqu'ici |
|---|---|---|
| **Claude Code** | un module masque les messages, les fichiers lus, la sortie des commandes et le prompt système, et écrit les vraies valeurs dans les fichiers. S'il ne se charge plus, les messages sont bloqués | en réel sous Linux, pas encore confirmé sous Windows |
| **Claude Cowork** | des outils montrent à Claude des fichiers masqués. Ce que vous tapez **n'est pas** masqué | en réel sous Linux. Demande des [réglages d'administrateur](docs/COWORK.md) |
| **L'API Claude** | un proxy local : une seule adresse à changer | en réel, avec les réponses en continu et les appels d'outils |
| **Les API au format OpenAI et Gemini** | le même proxy | tests automatiques seulement, jamais contre les vraies API |
| **Un chat web** (ChatGPT, Gemini, claude.ai) | deux raccourcis clavier : masquer le presse-papiers avant de coller, restaurer la réponse ensuite | Linux, et Windows 11 en machine virtuelle. Pas sous macOS |
| **claude.ai dans Chrome** | une extension | prototype, essayé sur une page de test |

Sous Windows, une icône près de l'horloge montre si veilgate vous protège. Les raccourcis du
chat web y sont **Ctrl+Alt+M** pour masquer et **Ctrl+Alt+R** pour restaurer. Pour les autres
systèmes, voir [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Ce qui passe quand même

Chaque jeu a été mesuré une seule fois, avant toute correction faite grâce à lui. Toutes les
données sont fausses et aucun document n'a été écrit par l'auteur de veilgate. Une valeur « a
fui » quand elle est arrivée entière au modèle.

| Jeu de test | Valeurs qui ont fui, réglage par défaut | Documents avec au moins une fuite | Presidio seul, valeurs qui ont fui |
|---|---|---|---|
| 300 documents de bureau, détection actuelle | **7,3 %**<!-- claim:first-look-sealed2 --> | 14,0 %<!-- claim:first-look-docs-sealed2 --> | 37,8 %<!-- claim:leak-presidio-sealed2 --> |
| 300 documents de bureau, détection précédente | 4,7 %<!-- claim:first-look-sealed --> | 12,0 %<!-- claim:first-look-docs-sealed --> | 33,2 %<!-- claim:leak-presidio-sealed --> |
| 2 000 phrases courtes pleines de noms et de formats étrangers, détection précédente | 44,0 %<!-- claim:first-look-public --> | 45,4 %<!-- claim:first-look-docs-public --> | 51,7 %<!-- claim:leak-presidio-public --> |

Sur le premier jeu, presque tout ce qui passe est un nom de personne : tapé en minuscules,
placé dans un champ de formulaire, ou d'origine slave ou africaine. Les e-mails, téléphones,
IBAN, numéros de sécurité sociale et SIRET ont tous été masqués.

Deux réglages plus stricts réduisent les fuites sur ce même jeu :

- `standard+list`, avec la liste de vos clients : 3,0 %<!-- claim:leak-list-sealed2 --> quand
  la moitié des noms y figurent ;
- `thorough`, avec un modèle d'IA local par Ollama : 3,1 %<!-- claim:leak-thorough-sealed2 -->,
  pour environ une demi-seconde par document avec une carte graphique de bureau.

Le détail et les commandes pour refaire chaque mesure sont dans
[docs/EVIDENCE.md](docs/EVIDENCE.md), en anglais.

## Ce que veilgate ne fait pas

- **Il n'anonymise pas.** Les étiquettes sont réversibles sur votre ordinateur : au sens du
  RGPD, les données restent personnelles. Une description peut aussi désigner quelqu'un sans
  le nommer. Il vous faut toujours une base légale et un contrat de sous-traitance avec
  Anthropic.
- **Il ne masque pas ce que vous tapez dans Cowork.** Mettez-y les données personnelles dans
  des fichiers, ou utilisez Claude Code.
- **Il ne lit ni les images ni les PDF.** Ils sont retenus. Le texte des fichiers Word, Excel
  et PowerPoint n'est masqué que par les outils de Cowork et les commandes de fichiers.

L'état complet, limites comprises, est dans [docs/STATUS.md](docs/STATUS.md), et le modèle de
sécurité dans [SECURITY.md](SECURITY.md), en anglais.

## Licence

[Apache 2.0](LICENSE). Copyright 2026 Zazel, voir [NOTICE](NOTICE).

La liste de prénoms vient du *Fichier des prénoms* de l'INSEE (édition 2023), sous Licence
Ouverte 2.0. Le modèle de langue français, `fr_core_news_md` de spaCy, est une œuvre séparée
sous licence LGPL-LR.

veilgate est un projet indépendant, sans lien avec Anthropic, OpenAI ou Google.
