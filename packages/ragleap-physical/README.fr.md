draft: not reviewed

# ragleap-physical

**Statut : pré-alpha. Simulation uniquement. Aucun élément ici ne commande de matériel réel.**

Une petite bibliothèque qui relie les agents IA de RagLeap à des simulateurs open source, afin que les
personnes puissent développer et tester en toute sécurité. L'observation passe avant tout. Chaque action
passe par une proposition, une approbation et une enveloppe de sécurité, définies à un seul endroit dans
le bridge. Le modèle ne peut pas modifier les limites.

## Ce qui fonctionne aujourd'hui (et ce qui ne fonctionne pas)

- Formats d'observation et de proposition (v0), quatre niveaux de capacité, enveloppe de sécurité,
  approbations liées à la proposition exacte, simulation à blanc, vérification du résultat et arrêt qui ne
  nécessite aucune approbation. Le tout est testé avec un petit simulateur intégré à un seul axe
  (bibliothèque standard uniquement).
- Exactement quatre outils pour un agent IA : lister les sources, obtenir une observation, obtenir l'enveloppe
  et proposer une action. Aucun ne peut approuver, appliquer, arrêter ou modifier une limite. Un petit serveur
  MCP (bibliothèque standard, écoute sur loopback par défaut, jeton bearer facultatif) les expose. Il est testé
  avec le SDK Python MCP officiel (`mcp>=1.28,<2`). Le client MCP propre à RagLeap n'a pas été lu ni testé :
  il pourrait nécessiter des modifications (par exemple pour HTTPS).
- Adaptateurs MuJoCo proposés en option : un en lecture seule et un adaptateur servo qui suit
  `set_position_target` en simulation, uniquement par l'intermédiaire du bridge.
- Limites de zone de travail : un pavé en x, y, z dans lequel chaque point suivi doit rester. La vérification
  a lieu sur l'état de départ, pendant la simulation à blanc et de nouveau pendant le mouvement réel, par
  courtes tranches. Si une zone de travail est définie et que l'adaptateur ne peut pas signaler les positions,
  toute action est refusée. Un modèle de bras à deux segments (simulateur intégré et MuJoCo) le met à l'épreuve.
- Une machine-outil simulée (usure de l'outil) : l'IA peut uniquement régler le décalage d'un outil, en
  micromètres, dans les limites de l'enveloppe (plage, taille de pas, intervalle minimal entre les changements).
  Le remplacement de l'outil est une action humaine, pas une commande. Les valeurs du modèle sont inventées ;
  il ne décrit pas une machine réelle. Voir le [tool offset glossary](docs/industry/tool-offset-glossary.md).
- Renforcé après une revue indépendante (voir le CHANGELOG) : contrôles plus stricts des entrées et des
  prédictions, et interdiction de s'auto-approuver.
- Un modèle de bras à trois articulations (XML MuJoCo dans `examples/robots/`, avec un simulateur intégré),
  un faux adaptateur ROS 2 en lecture seule hors ligne qui ne nécessite aucune installation ROS, ainsi qu'une
  expérience de reproductibilité dans `benchmarks/` (rejeu exact dans un même environnement installé ;
  aucune reproductibilité entre machines n'est revendiquée).
- Une console opérateur (`ragleap_physical.console`) : l'interface humaine du bridge. Une personne identifiée
  voit les propositions en attente, approuve le condensat exact, applique l'action et peut arrêter le système.
  Loopback uniquement, un jeton par personne ; le nom de la personne qui approuve provient du jeton, jamais
  de la requête. Ce n'est pas un outil : l'IA ne peut pas y accéder.
- Deux faux systèmes industriels en lecture seule, sans réseau, compteur réel ni machine réelle : un site
  énergétique simulé et un lecteur de documents MTConnect avec des limites strictes (il refuse les DTD et les
  entités, et limite la taille). Ces adaptateurs sont en lecture seule : ils lisent uniquement les documents
  que vous leur fournissez et n'envoient rien. Voir `docs/industry/observe-only-adapters.md` et le guide de
  première heure `docs/first-hour.md`.
- Non implémentés : un deuxième simulateur, le matériel réel, les clients Java et npm.
- Une simulation n'est pas la réalité. Un test de simulation réussi ne prouve rien au sujet d'une machine réelle.

## Toujours hors périmètre

Systèmes de sécurité vitale, dispositifs médicaux, véhicules sur la voie publique, armes et tout élément
susceptible de blesser des personnes sans arrêt matériel indépendant.

## Documentation

- Plan, décisions, règles de sécurité et conventions : [docs/HANDOVER.md](docs/HANDOVER.md)
- Conception (formats, enveloppe de sécurité, modèle de menaces) : [docs/design/phase0-interface.md](docs/design/phase0-interface.md)
- Engagements associés aux numéros de version et critères d'utilisation de 0.1.0 et 1.0.0 : [docs/versioning.md](docs/versioning.md)

## Essayer

```
pip install -e ".[test]"          # core only, standard library
pip install -e ".[mujoco,test]"   # with the optional MuJoCo adapter
pip install -e ".[test,interop]"  # also runs the MCP SDK interop test
pytest
python examples/demo_fake.py
python examples/two_link_workspace_demo.py
```

Signalez les vulnérabilités de manière privée via l'onglet Security du dépôt (voir `SECURITY.md`).

## Autres langues (brouillons, non relus par des locuteurs natifs)

L'anglais (ce fichier) est le texte original : si une traduction diffère, faites confiance au texte anglais.
Le texte espagnol a été rédigé par un locuteur natif avec des outils de traduction et n'a pas été relu par
une deuxième personne.

[English (original)](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-physical/README.md) · [Hindi](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-physical/README.hi.md) · [Tamil](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-physical/README.ta.md) · [Chinese, Simplified](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-physical/README.zh-CN.md) · [Spanish](https://github.com/ragleap/ragleap-core/blob/main/packages/ragleap-physical/README.es.md)
