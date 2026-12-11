import json

import click

from praetorian_cli.handlers.chariot import chariot
from praetorian_cli.handlers.cli_decorators import cli_handler
from praetorian_cli.sdk.model.globals import Risk, Seed, Asset
from praetorian_cli.ui.entity_resolver import resolve_entity_reference


@chariot.group()
def update():
    """ Update an entity in Guard """
    pass


@update.command()
@cli_handler
@click.argument('key', required=True)
@click.option('-s', '--status', type=click.Choice([s.value for s in Asset]), help='The status of the asset')
@click.option('-f', '--surface', required=False, default='', help=f'Attack surface of the asset', show_default=False)
@click.option('--secret', default=None,
              help='For WebApplication assets, the credential ID to set as the default credential')
@click.option('--no-cascade', is_flag=True, default=False,
              help='Change the status of the given asset only, not of all related assets')
def asset(chariot, key, status, surface, secret, no_cascade):
    """ Update the status, surface, or default credential of an asset

    A status change applies to the asset's whole application group, as in the web UI.
    For "#asset#www.example.com#1.2.3.4", that is every asset under www.example.com
    (including its other IPs) and web applications on https://www.example.com.
    Use --no-cascade to change only the given asset.

    \b
    Argument:
        - KEY: an asset key, hostname, IP, or friendly name

    \b
    Example usages:
        - guard update asset "#asset#www.example.com#1.2.3.4" -s F
        - guard update asset "#asset#www.example.com#1.2.3.4" -s F --no-cascade
        - guard update asset "#asset#www.example.com#1.2.3.4" -f internal
        - guard update asset "#webapplication#https://app.example.com" --secret abc-123
    """
    has_asset_only_fields = surface or secret is not None
    if not status and not has_asset_only_fields:
        raise click.UsageError('Nothing to update: pass --status, --surface, or --secret')

    key = resolve_entity_reference(chariot, key, 'asset')
    if status and not no_cascade:
        chariot.assets.cascade(key, status)
        # Surface and secret never cascade, so they go to the given asset alone.
        if has_asset_only_fields:
            chariot.assets.update(key, None, surface, secret=secret)
    else:
        chariot.assets.update(key, status, surface, secret=secret)


@update.group()
def credential():
    """Update endpoint authorization for existing credentials."""
    pass


@credential.command('active-directory')
@cli_handler
@click.argument('credential_id')
@click.option('-e', '--endpoint', 'endpoint_ids', multiple=True, required=True,
              help='Aegis v2 endpoint ID to authorize (repeatable)')
def credential_active_directory(sdk, credential_id, endpoint_ids):
    """Authorize an existing AD credential for additional Aegis endpoints.

    Existing endpoint authorizations are preserved. Authentication material is
    not read or rotated.
    """
    result = sdk.credentials.authorize_active_directory(
        credential_id,
        endpoint_ids,
    )
    click.echo(json.dumps(result, indent=2))


@update.command()
@cli_handler
@click.argument('key', required=True)
@click.option('-s', '--status', type=click.Choice([s.value for s in Risk]), help=f'Status of the risk')
@click.option('-c', '--comment', default='', help='Comment for the risk')
@click.option('--title', '-t', default=None, help='Human-readable title for the risk')
@click.option('-g', '--tag', 'tags', multiple=True, help='Tag for the risk (can be specified multiple times)')
def risk(chariot, key, status, comment, title, tags):
    """ Update the status and comment of a risk

    \b
    Argument:
        - KEY: a risk key or friendly name

    \b
    Example usages:
        - guard update risk "#risk#www.example.com#CVE-2024-23049" --status OH --comment "Open it as a high severity risk"
        - guard update risk "#risk#www.example.com#open-ssh-port" --status RH --comment "John stopped sshd on the server"
        - guard update risk "#risk#www.example.com#CVE-2024-23049" --tag resolved --tag verified
    """
    key = resolve_entity_reference(chariot, key, 'risk')
    chariot.risks.update(key, status, comment, title, tags)


@update.command()
@cli_handler
@click.argument('key', required=True)
@click.option('-s', '--status', type=click.Choice([s.value for s in Seed]), required=True,
              help='The status of the seed')
def seed(chariot, key, status):
    """ Update the status of a seed

    \b
    Argument:
        - KEY: the key of an existing seed

    \b
    Example usages:
        - guard update seed "#asset#example.com#example.com" -s A
        - guard update seed "#asset#1.1.1.0/24#1.1.1.0/24" -s F
    """
    
    chariot.seeds.update(key, status)

@update.command()
@cli_handler
@click.argument('key', required=True)
@click.option('-s', '--status', type=click.Choice([s.value for s in Seed]), required=True,
              help='The status of the preseed')
def preseed(chariot, key, status):
    """ Update the status of a preseed

    \b
    Argument:
        - KEY: the key of an existing preseed

    \b
    Example usages:
        - guard update preseed "#preseed#whois+company#Example Company" -s A
    """
    chariot.preseeds.update(key, status)


@update.command()
@cli_handler
@click.argument('schedule_id', required=True)
@click.option('--pause', 'action', flag_value='pause', help='Pause the schedule')
@click.option('--resume', 'action', flag_value='resume', help='Resume the schedule')
def schedule(chariot, schedule_id, action):
    """ Pause or resume a capability schedule

    \b
    Argument:
        - SCHEDULE_ID: the ID of an existing schedule

    \b
    Example usages:
        - guard update schedule abc123-def456 --pause
        - guard update schedule abc123-def456 --resume
    """
    if not action:
        raise click.UsageError('Must specify --pause or --resume')

    if action == 'pause':
        chariot.schedules.pause(schedule_id)
        click.echo(f'Schedule {schedule_id} paused')
    else:
        chariot.schedules.resume(schedule_id)
        click.echo(f'Schedule {schedule_id} resumed')