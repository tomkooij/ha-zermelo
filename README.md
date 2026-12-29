# Zermelo voor Home Assistant

Je Zermelo-rooster als agenda en sensoren in Home Assistant. De integratie leest alleen; ze wijzigt niets in Zermelo.

## Installeren

**Handmatig:** kopieer `custom_components/zermelo` naar `/config/custom_components/zermelo` en herstart Home Assistant.

**Via de Marketplace (HACS):** voeg `https://github.com/tomkooij/ha-zermelo` toe als aangepaste repository, categorie *Integratie*, en installeer Zermelo. Herstart daarna Home Assistant.

## Instellen

1. Maak in het Zermelo-portal een koppelcode aan (*Instellingen > Koppel externe applicatie*). Een code werkt één keer.
2. Ga in Home Assistant naar *Instellingen > Apparaten & diensten > Integratie toevoegen > Zermelo*.
3. Vul de school in (het deel vóór `.zportal.nl`) en de koppelcode. Een bestaand API-token mag ook.
4. Laat *Ander rooster* leeg voor je eigen rooster. Met een leerlingnummer of docentcode zie je een ander rooster, als het account dat mag bekijken.

Voor meer roosters voeg je de integratie vaker toe. Verloopt het token, dan vraagt Home Assistant vanzelf om een nieuwe koppelcode.

## Entiteiten

| Entiteit | Inhoud |
|---|---|
| Agenda | Alle afspraken, met lokaal, lesuur, groep en docent |
| Volgende les | Eerstvolgende afspraak die nog moet beginnen; details in de attributen |
| Begin lesdag / Einde lesdag | Van vandaag; na de laatste les van de volgende lesdag (tot 3 weken vooruit). *Begin lesdag* heeft alle lessen van die dag in het attribuut `lessons` |
| Roosterwijzigingen | Aantal komende gewijzigde of vervallen afspraken, met de lijst in de attributen |
| Token verloopt | Vervaldatum, als het account die mag opvragen |

Vervallen lessen tellen niet mee voor *Volgende les* en *Begin/Einde lesdag*. In de agenda staan ze alleen als je dat bij de opties aanzet. Daar kies je ook welke soorten afspraken meetellen, bijvoorbeeld zonder activiteiten.

Het rooster wordt elk kwartier ververst. Bij een storing worden de entiteiten *niet beschikbaar*, zodat een storing nooit op een vrije dag lijkt.

## Voorbeeld: wekker 75 minuten voor de eerste les

```yaml
triggers:
  - trigger: time
    at:
      entity_id: sensor.rooster_abc_begin_lesdag
      offset: "-01:15:00"
actions:
  - action: light.turn_on
    target:
      entity_id: light.slaapkamer
```

De namen van je eigen entiteiten staan op de apparaatpagina van de integratie.

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```

Home Assistant ondersteunt Windows niet; draai de tests op Linux, macOS of WSL.
