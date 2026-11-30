# OrdoPro backend

[![Tests](https://github.com/mynotif/mynotif-backend/actions/workflows/tests.yml/badge.svg)](https://github.com/mynotif/mynotif-backend/actions/workflows/tests.yml)
[![codecov](https://codecov.io/github/mynotif/mynotif-backend/graph/badge.svg?token=RPS12B9119)](https://codecov.io/github/mynotif/mynotif-backend)
[![Deployment](https://github.com/mynotif/mynotif-backend/actions/workflows/deployment.yml/badge.svg)](https://github.com/mynotif/mynotif-backend/actions/workflows/deployment.yml)

## URLs

- :tada: https://api.ordopro.fr/
- :memo: https://api.ordopro.fr/swagger/
- :memo: https://api.ordopro.fr/redoc/
- :goal_net: https://andre-5t.sentry.io/issues/?project=6257099

## Install

Install Python 3.13 and uv 0.11.12 first. `make` checks the uv version. From a
clean checkout, the development environment is synchronized from the committed
`requirements-dev.txt` lock, including the editable local package and production
pins in `requirements.txt`:

```sh
make virtualenv/test
cp .env.example .env
```

## :tada: run

```sh
make run/dev
```

## :test_tube: test

```sh
make unittest
```

## Continuous integration and deployment

Pushes and pull requests run the `Tests` workflow with read-only repository
permissions. It installs dependencies, runs lint and the synthetic pytest suite,
and checks for missing migrations against disposable in-memory SQLite. It does
not need AWS credentials or a remote database. External services are mocked in
the tests; Sentry and instance-metadata credential lookup are disabled. CI rejects
`.env` files in the checkout and its ancestor directories before loading settings.
Dependency and tooling downloads still require network access. CI pins uv 0.11.12
and caches uv downloads by the requirements files. The dev lock pins Ruff and
the other Python test tools. It is generated for Python 3.13.

Coverage is generated locally as `coverage.xml` and HTML by `make unittest`; CI
no longer uploads it to Codecov or uses its token. The badge above is historical.
SQLite tests do not establish PostgreSQL or production compatibility. To reproduce
the checks, use a clean checkout without a `.env`, Python 3.13, uv 0.11.12,
Terraform and Node:

```sh
make virtualenv/test
make lint
DATABASE_ENGINE=django.db.backends.sqlite3 DATABASE_NAME=:memory: \
  DATABASE_HOST= DATABASE_USER= DATABASE_PASSWORD= DATABASE_PORT= \
  PRODUCTION=0 SENTRY_DSN= AWS_EC2_METADATA_DISABLED=true make unittest
DATABASE_ENGINE=django.db.backends.sqlite3 DATABASE_NAME=:memory: \
  DATABASE_HOST= DATABASE_USER= DATABASE_PASSWORD= DATABASE_PORT= \
  PRODUCTION=0 SENTRY_DSN= AWS_EC2_METADATA_DISABLED=true make run/migrations/check
```

Use an environment without real provider credentials or inherited application
configuration. The workflow contains the full synthetic environment. Do not copy
production configuration to run these checks.

`Deployment` is disabled in repository Actions settings and must remain disabled
after this change. Its only code trigger is manual `workflow_dispatch`: every
sensitive job also requires `main` and the `confirm_production` input (false by
default). A passing CI or merged PR does not authorize deployment. Re-enabling
and dispatching it require a separate production operation with authorization,
current CI, backup/migration review and a rollback plan. No production dispatch
is needed to validate this change. The gated migrations job provisions the same
pinned uv version before invoking the Makefile; Docker keeps its pip based image.

The first push of a branch changing these workflows must already contain the
corrected deployment trigger; never publish that branch at the old revision first.
Before publishing, confirm Deployment is disabled and inspect active runs without
blindly cancelling them. If reverting the CI change, keep Deployment disabled and
retain its manual-only gates; do not restore automatic deployment on push.

## :rotating_light: linting

```sh
make lint
make format
```

Python formatting uses Ruff 0.14.1 (`make lint/ruff` checks without writing;
`make format/ruff` applies formatting). isort and Flake8 remain separate lint
checks with their existing rules. Terraform and Prettier checks are unchanged.

## Requirements bump

The production lock is `requirements.txt`; `requirements-dev.txt` adds pinned
development tools while constraining all shared packages to production versions.
CI runs `make lock/check` to catch stale dev pins. Review lock diffs before
committing them. Regenerate only the intended lock:

```sh
make -B requirements.txt
make -B requirements-dev.txt
```

These commands use `uv pip compile`; neither requests a dependency upgrade by
default. Docker continues to install the production lock with pip, without uv
in the runtime image. Lambda packaging continues to use its existing Python
3.12 `src/lambdas/requirements.txt` lock.

## Docker

```sh
make docker/build
make docker/run
```

## Démonstration Docker locale

Depuis un checkout, Docker avec Compose v2 suffit. Cette commande construit
l’image démo, applique les migrations, initialise 150 patients (noms et villes
Faker `fr_FR`) et 600 ordonnances synthétiques, puis démarre le serveur :

```sh
docker compose --env-file /dev/null -f docker-compose.demo.yml up --build -d
```

L’API est disponible sur <http://127.0.0.1:8000/swagger/>. Le compte de démo est
`demo@example.invalid`, mot de passe `OrdoPro-demo-local-293`. C’est un compte
normal sans droits administrateur. Les patients et les ordonnances utilisent
les routes privées existantes. Pour obtenir un jeton Bearer :

```sh
curl -sS -X POST http://127.0.0.1:8000/api/v2/auth/sessions/ \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.invalid","password":"OrdoPro-demo-local-293"}'
```

Copier `access_token` dans la variable suivante pour consulter les patients :

```sh
DEMO_ACCESS_TOKEN='<access_token>'
curl -sS 'http://127.0.0.1:8000/api/v2/patients/?page_size=100' \
  -H "Authorization: Bearer $DEMO_ACCESS_TOKEN"
```

La seconde page utilise `page=2`. Les quatre ordonnances d’un patient sont
accessibles avec le même en-tête sur
`/api/v2/patients/<id>/prescriptions/`. Les noms, villes, rues et codes postaux
sont fictifs, générés avec Faker `fr_FR`.
Les téléphones numériques commencent par `0000000`, les identifiants de santé
par `00` (15 chiffres) et les codes de caisse par `000000` (9 chiffres) :
ces valeurs uniques sont volontairement inutilisables. Les fichiers restent
vides. Aucune intégration, messagerie ou tâche d’envoi ne démarre. Les limites de
création du compte gratuit restent applicables aux opérations manuelles.

À l’initialisation, chaque patient a une ordonnance expirée depuis 14 jours, une
qui expire dans 3 jours et deux valides encore 45 et 120 jours. Ces dates sont
conservées au fil des redémarrages et les statuts évoluent avec le temps.

Le projet Compose `ordopro-demo` publie uniquement le port loopback 8000, utilise
le bridge Compose par défaut et son volume nommé `ordopro-demo_demo_data`. Aucun `.env`
applicatif ni montage de dossier hôte n’est utilisé ; `--env-file /dev/null`
évite aussi le chargement implicite du `.env` par Compose. L’environnement du
service est explicite et les fichiers `.env` sont exclus de l’image. N’y charger
que des données fictives : le mode DEBUG et les identifiants connus sont réservés
à cet usage local.

Un redémarrage conserve le volume, les identifiants des lignes et les éditions.
Le compte réservé existant provoque un chargement ignoré, sans remise à zéro ni
réparation automatique d’un jeu modifié. Une erreur de migration ou de chargement
arrête le démarrage avant Gunicorn ; le chargement est transactionnel.

```sh
docker compose --env-file /dev/null -f docker-compose.demo.yml logs web
docker compose --env-file /dev/null -f docker-compose.demo.yml down
```

`down` conserve le volume pour le prochain démarrage. Pour supprimer
explicitement toutes les données de cette démo et repartir à vide, utiliser
`docker compose --env-file /dev/null -f docker-compose.demo.yml down --volumes`.
La commande `seed_demo` refuse l’exécution sans `ORDOPRO_SEED_DEMO=1`, sans DEBUG,
ou hors de la base SQLite dédiée `/var/lib/ordopro-demo/db.sqlite3`. Faker est
installé uniquement dans le stage Docker `demo` et les dépendances de test ;
l’image construite par défaut conserve sa commande habituelle.

## Terraform

Deployment:

```sh
AWS_PROFILE=<aws_profile> make devops/terraform/plan
```

## Learn More

You can learn more in the api rest framework(https://www.django-rest-framework.org/)

You can learn more build API(https://insomnia.rest/)

You can learn more in django(https://www.djangoproject.com/)

## Préparation de la recherche patients M03 (#267)

La recherche v2 est préparée par quatre colonnes privées dérivées, normalisées
NFD → suppression des marques Unicode M → casefold. Les comparaisons restent
SQL, AND entre termes / OR entre firstname, lastname, city et phone. Le schéma v1
reste inchangé. Cette préparation ne rend aucune route v2 disponible à elle seule.

La migration 0014 ajoute les colonnes nullable sans défaut ni index. Le
lock_timeout PostgreSQL 2 s, confirmé explicitement, précède chaque ADD/DROP dans
la même transaction et limite l'attente du bref verrou de métadonnées. 0015
remplit les colonnes par lots de 500, avec protection des sources concurrentes. Le backfill initial ne suffit pas pendant un rolling deploy :
les anciennes instances peuvent toujours écrire des colonnes NULL ou périmées.
Après retrait de tous les anciens écrivains, exécuter explicitement la réparation
puis le contrôle avant activation des lectures v2 (commande de production soumise
à autorisation, aucune exécution production effectuée ici) :

```sh
venv/bin/python src/manage.py repair_patient_search --batch-size 500
venv/bin/python src/manage.py repair_patient_search --check --batch-size 500
```

La commande n'affiche ni identifiant ni donnée métier. Les écritures ORM normales,
partielles et bulk maintiennent ces colonnes; les expressions sur les quatre
sources dans update/bulk sont refusées. SQL brut et anciens écrivains sont hors
invariant. Ne pas activer la recherche tant qu'ils restent actifs. Un rollback
retire les routes v2 d'abord et conserve les colonnes; ne pas annuler la migration
DDL sous des instances qui interrogent ces colonnes.

Tests synthétiques reproductibles, sans .env ni secrets hérités :

```sh
make virtualenv/test
scripts/m03-synthetic.sh make unittest
scripts/m03-synthetic.sh make lint
scripts/m03-synthetic.sh make run/migrations/check
```

La qualification PostgreSQL synthétique distingue les droits ORM du RLS
historique : FORCE RLS sans policy interdit les lignes à un rôle sans BYPASSRLS.
Les tests avec superuser synthétique prouvent l'isolation ORM A/B, sans qualifier
le rôle de production. Aucun changement de policy RLS n'est inclus; le rôle réel
et les journaux PostgreSQL/proxy/hébergement restent à qualifier avant activation.

## Private patient reads v2

M03-C adds Bearer-only, paginated patient reads alongside the existing v1 API.
See [the read contract and privacy/rollout limits](docs/reads-v2.md).
The synthetic environment runner is `scripts/m03-synthetic.sh`; the loopback
HTTP route proof is `scripts/m03-http-proof.py`. These do not qualify production
or the future Android adapters.

Les résumés d’ordonnances v2 sont décrits dans [prescriptions-v2](docs/prescriptions-v2.md), avec les preuves synthétiques et limites dans [Verify #269](docs/agentic/work/269/verify.md).

## Contrat métier C12 — dates et rappels

Le [contrat C12](docs/c12-reminder-contract.md) fixe les règles approuvées et les
cas synthétiques T01–T25. Son adoption documentaire sous #229 ne réalise pas
B06/#236 et ne qualifie ni les envois ni la production.
