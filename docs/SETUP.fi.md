# Vacuum Stats – käyttöönotto

*In English: [SETUP.md](SETUP.md)*

Tämä ohje vie asennuksesta kojelaudan korttiin, jossa näkyvät imurisi tilastot. Aikaa kuluu noin kymmenen minuuttia.

## Mitä tarvitaan

- **Home Assistant 2025.3 tai uudempi.**
- **Robotti-imuri Home Assistantissa.** Roborockin imureista saadaan eniten tietoa Home Assistantin oman Roborock-integraation kautta. Mikä tahansa `vacuum`-entiteetti toimii suppeammin.
- **Valinnaisesti: telakan pistorasian kulutusta mittaava älypistorasia**, jolla on energia-anturi (kWh) ja teho-anturi (W), esimerkiksi Shelly Plug. Ilman sitä saat siivouskerrat, ajat ja pinta-alat, mutta et sähkönkulutusta.

## 1. Asennus

Asenna molemmat osat. **Integraatio** kerää ja tallentaa tilastot, ja **kortti** näyttää ne.

### HACS:lla

1. HACS → ⋮ → **Custom repositories**:
   - lisää `https://github.com/fraatti/vacuum-stats`, tyyppi **Integration**
   - lisää `https://github.com/fraatti/vacuum-stats-card`, tyyppi **Dashboard**
2. Asenna **Vacuum Stats** ja **Vacuum Stats Card**.
3. Käynnistä Home Assistant uudelleen.

### Käsin

1. Kopioi tämän repon `custom_components/vacuum_stats` kansioon `<config>/custom_components/vacuum_stats`.
2. Kopioi `vacuum-stats-card.js` [kortin uusimmasta julkaisusta](https://github.com/fraatti/vacuum-stats-card/releases) tiedostoksi `<config>/www/vacuum-stats-card.js`.
3. Asetukset → Kojelaudat → ⋮ → **Resurssit** → **Lisää resurssi**: URL `/local/vacuum-stats-card.js`, tyyppi **JavaScript-moduuli**.
4. Käynnistä Home Assistant uudelleen.

## 2. Integraation kytkeminen imuriin

Asennus ei vielä kytke mitään. Integraatio lisätään kerran jokaista imuria kohden:

1. Asetukset → Laitteet ja palvelut → **Lisää integraatio** → **Vacuum Stats**.
2. Valitse **imuri**.
3. Jos telakan pistorasian kulutus mitataan, valitse sen **energia-anturi (kWh)** ja **teho-anturi (W)**. Kokonaiskulutus tulee energia-anturista. Teho-anturin avulla kulutus jaetaan valmiustilaan, lataukseen, mopin pesuun, mopin kuivaukseen ja roskien tyhjennykseen.
4. Valitse **Lähetä**.

<img src="images/setup-dialog.png" width="420" alt="Vacuum Stats -asetusikkuna, jossa on valittu imuri, energia-anturi ja teho-anturi">

Imurin muut entiteetit integraatio löytää itse imurilta ja sen telakalta: tila, akku, siivottu ala ja aika, moppi kiinni, siivoustila, kuivausaika, kartta ja virheet.

## 3. Mitä sen jälkeen tapahtuu

Heti lähettämisen jälkeen integraatio lukee kaiken historian, joka Home Assistantilla on vielä tallessa, ja rakentaa siitä siivouskerrat. Oletuksena historiaa säilytetään 10 päivää, ja sen voi muuttaa asetuksella `recorder: purge_keep_days`. Siitä eteenpäin integraatio tallentaa jokaisen siivouksen pysyvästi, Home Assistantin historiasta riippumatta.

Integraatio luo laitteen **"<imurin nimi> Stats"** ja sille nämä anturit:

<img src="images/device-sensors.png" width="520" alt="Saros 20 Stats -laitteen sivu antureineen: siivouskerrat, siivousaika, siivottu ala, energia, valmiustilan teho, viimeisin siivous ja latauksen luvut">

| Anturi | Merkitys |
|---|---|
| Cleanings, Cleaning time, Cleaned area | Kokonaismäärät vanhimmasta historiasta alkaen |
| Energy, Energy standby, Energy mop drying… | Energia yhteensä ja toiminnoittain (neljä muuta toimintoa on oletuksena pois päältä) |
| Standby power | Telakan teho, kun imuri ei tee mitään: viimeisen 30 päivän mediaani |
| Last cleaning … | Viimeisimmän siivouksen päättymisaika, tyyppi, kesto, ala, energia ja käytetty akku |
| Charging energy / time per battery percent | Siivouksista opittu. Jos arvo nousee kuukausien mittaan, akku vanhenee. |

Kokonaismääristä kertyy pitkän aikavälin tilastoa, joten ne toimivat myös tilastokuvaajissa ja yksittäisenä laitteena **Energia-näkymässä**.

## 4. Asetusten muuttaminen jälkikäteen

Asetukset → Laitteet ja palvelut → Vacuum Stats → ⚙ **Määritä**:

<img src="images/options-dialog.png" width="380" alt="Vacuum Stats -asetukset: energia- ja teho-anturi sekä kaikki tunnistetut entiteetit">

- Vaihda tai poista energia- ja teho-anturi.
- Aseta, kuinka monen päivän teho- ja toiminta-aikajanat säilytetään (oletus 400).
- Vaihda mikä tahansa tunnistettu entiteetti toiseen, tai tyhjennä kenttä, jos sitä ei haluta käyttää. Entiteetit, joihin et koske, seuraavat jatkossakin automaattista tunnistusta.

Tallennus käynnistää integraation uudelleen, eikä jo kerätty data katoa. Imurin tai anturien uudelleennimeäminen ei vaadi muutoksia tänne. Jos haluat tilastot toisesta imurista, lisää integraatio sille erikseen.

## 5. Kortin lisääminen

1. Avaa kojelauta → ✏ **Muokkaa** → **Lisää kortti** → **Kortin mukaan** → hae **Vacuum Stats Card**.
2. Valitse **imuri**. Kun integraatio on käytössä, muuta ei tarvita, sillä kortti saa kaiken integraatiolta.
3. Halutessasi voit asettaa otsikon, oletusjakson, listassa näytettävien siivousten määrän, enimmäisleveyden ja näytettävät osiot.

<img src="images/card-editor.png" width="360" alt="Kortin editori: imuri, otsikko, oletusjakso, listan siivousten määrä, enimmäisleveys, energia- ja teho-anturi sekä näytettävät osiot">

**Tietokoneella** kannattaa antaa kortille tilaa. Kun kortti on yli noin 720 px leveä, se mahtuu yhdelle näytölle: vasemmalla ovat pylväät ja siivoukset, oikealla aikajana sekä välilehdet *Energia toiminnoittain*, *Tehokkuus* ja *Akun kunto*. Laita kortti näkymään, jonka tyyppi on **Paneeli (yksi kortti)** (muokkaa näkymää → *Näkymän tyyppi*), ja aseta kortille **Enimmäisleveys**, esimerkiksi 1100 px. Silloin kortti ei veny koko ruudun levyiseksi. Puhelimessa kortti näytetään yhtenä sarakkeena.

<img src="images/card-desktop.png" alt="Kortti tietokoneella kahdessa sarakkeessa, 1100 px leveänä">

Kortin editorin energia- ja teho-kenttiä käytetään vain silloin, kun integraatiota **ei** ole asennettu. Silloin kortti laskee kaiken selaimessa Home Assistantin historiasta.

## 6. Mitä kortti näyttää

**Nyt.** Nimen alla oleva rivi kertoo, mitä robotti tekee juuri nyt (siivoaa, palaa telakkaan, latautuu, kuivattaa moppeja ja kuinka kauan kuivausta on jäljellä…). Rivillä näkyvät myös kartta, akun varaus, telakan teho ja mahdollinen virhe. Värillinen pallo käyttää samoja värejä kuin aikajana.

**Tunnusluvut ja energia ajan mittaan.** Siivouskerrat, aika, pinta-ala, energia, energia siivousta kohden ja valmiustilan teho valitulta jaksolta: 7 päivää, 30 päivää, 12 kuukautta tai kaikki. Pylväät jakavat kunkin päivän energian toiminnoittain: valmiustila, lataus, lataus ja kuivaus, mopin kuivaus, mopin pesu ja roskien tyhjennys. Näin moppauspäivät erottuvat heti. Kuvaajan voi vaihtaa näyttämään myös siivouskerrat, ajan tai pinta-alan. Päivää napauttamalla se avautuu alempana olevalle aikajanalle. Jaksonappien vieressä olevilla ‹ › -nuolilla pääsee aiempiin viikkoihin, 30 päivän jaksoihin tai vuosiin. Integraatio säilyttää jokaisen siivouksen ja päivän, joten taaksepäin pääsee niin pitkälle kuin sillä on tietoja. Nuolten välissä olevasta painikkeesta palaa nykyiseen jaksoon.

<img src="images/card-overview.png" width="420" alt="Robotin nykytila nimen alla, ‹ › -jaksonvalinta, tunnusluvut ja päivittäiset energiapylväät toiminnoittain">

**Siivoukset.** Jokainen siivous tyypin, kartan, keston, pinta-alan ja energian kanssa. Avaa siivous napauttamalla, niin näet:
- vaiheet (imurointi → moppaus)
- akun käytön ja latausajan
- mopin pesut ja kuivausajan sekä arvion kuivauksen osuudesta
- keskeytykset
- energian toiminnoittain.

Viimeisin siivous näkyy heti, vaikka telakka kuivaisi vielä moppia.

<img src="images/card-session-details.png" width="420" alt="Siivouslista, jossa viimeisin moppaus on avattu: vaiheet, akku, lataus, kuivaus, pesut ja energian jakauma">

**Energia toiminnoittain, tehokkuus ja akun kunto.** Mihin sähkö kuluu; m²/h, Wh/m² ja Wh/kerta siivoustyypeittäin; sekä akun kunto ajan mittaan. Akun trendi tulee näkyviin, kun siivouksia on kertynyt noin kahden kuukauden ajalta.

<img src="images/card-energy-efficiency-battery.png" width="420" alt="Energia toiminnoittain, tehokkuustaulukko siivoustyypeittäin ja kaksi akun kunnon kuvaajaa">

**Teho ja toiminta.** Kortin alimpana on yhden päivän aikajana:
- Viiva on telakan teho (5 minuutin keskiarvo), ja taustaväri kertoo, mitä robotti teki: siivosi, latasi, pesi tai kuivasi moppia tai tyhjensi roskia.
- Päivän siivoukset näkyvät palkkeina viivan yläpuolella tyypin, kartan, pinta-alan ja energian kanssa. Palkin tumma osa on itse siivous ja vaalea osa sen jälkeinen telakan työ.
- Lyhyet piikit, jotka keskiarvo piilottaa, on merkitty arvoineen: roskien tyhjennys noin 500 W ja mopin pesu noin 1,3 kW.
- Osoittamalla kaaviota näet kellonajan, tehon ja toiminnan.
- Päivää vaihdetaan ‹ ›-painikkeilla. Siivouksen tiedoista pääsee suoraan sen päivään linkillä *Näytä aikajanalla*.

Siivouksen aikana telakka ei kuluta mitään, koska robotti on poissa. Sähkö kuluu vasta jälkikäteen latauksessa.

<img src="images/card-timeline.png" alt="Päivän tehokäyrä toimintojen värien päällä: aamulla imurointi, jonka jälkeen 518 W:n roskien tyhjennys ja lataus; iltapäivällä moppaus, 1,3 kW:n mopin pesu, lataus ja kuivaus sekä kolmen tunnin mopin kuivaus noin 50 W:lla">

Integraatio säilyttää päivien aikajanat oletuksena 400 päivää, mikä vie noin 2,5 kt päivää kohden. Säilytysaikaa voi muuttaa integraation asetuksista kohdasta *Aikajanojen säilytys (päivää)*. Ilman integraatiota kortti näyttää vain ne päivät, jotka Home Assistantin historiassa vielä on.

Kortti seuraa Home Assistantin kieltä (suomi ja englanti).

## Sähkökatkot ja telakka ilman virtaa

Mitään ei tarvitse tehdä. Kokonaismäärät seuraavat aina pistorasian omaa energiamittaria, joten sähkökatko tai Home Assistantin uudelleenkäynnistys ei lisää eikä hävitä energiaa. Jos myös Home Assistant oli katkon aikana sammuksissa, viimeistä tehoarvoa ei venytetä katkon yli, vaan aika näkyy aikajanalla tyhjänä. Jos telakalta puuttui virta silloin, kun robotin olisi pitänyt latautua, siivouksen tiedoissa lukee *keskeytyi – ei mukana akun kunnossa*, eikä sitä käytetä akun lukujen laskemiseen. Vinkki: aseta älypistorasia kytkeytymään takaisin päälle sähkökatkon jälkeen.

## Ongelmatilanteita

| Mitä näkyy | Mitä tehdä |
|---|---|
| Kortissa lukee "Laskettu Home Assistantin historiasta" | Integraatiota ei ole asennettu tai otettu käyttöön tälle imurille. Kortin alareunassa on silloin linkki ohjeeseen tai **Ota käyttöön**. Heti uudelleenkäynnistyksen jälkeen Home Assistant voi vielä käynnistyä, ja kortti yrittää uudelleen seuraavalla päivityksellä. |
| Energialukuja ei ole | Lisää energia- ja teho-anturi integraation asetuksissa. Energiaa lasketaan siitä hetkestä eteenpäin. |
| Imuroinnin ja moppauksen erottelu, pinta-ala tai akun luvut puuttuvat | Imuri ei tarjoa kyseisiä entiteettejä, tai niitä ei löytynyt. Valitse ne integraation asetuksissa. |
| Anturit näyttävät "tuntematon" heti asennuksen jälkeen | Historiaa ei vielä ole. Arvot täyttyvät ensimmäisen siivouksen jälkeen. |
| Luvut näyttävät väärältä muutoksen tai vian jälkeen | Paina **<imurin nimi> Stats** -laitteen kohdassa *Määritykset* painiketta **Laske tilastot uudelleen**. Se laskee kaiken uudelleen siitä historiasta, joka Home Assistantilla vielä on. Vanhemmat tilastot säilyvät ennallaan. |

## Poistaminen

1. **Poista ensin integraation merkintä:** Asetukset → Laitteet ja palvelut → Vacuum Stats → ⋮ → **Poista**. Samalla poistuvat sen tallentamat siivoukset, päivät ja päivien aikajanat (tiedostot `.storage/vacuum_stats.<id>` ja `.storage/vacuum_stats.<id>.timeline`). Home Assistant poistaa myös sen laitteen ja anturit.
2. **Poista kortti** kojelaudoilta.
3. **Poista koodi.**
   - Jos asensit HACSilla: HACS → Vacuum Stats → ⋮ → **Poista**, ja sama Vacuum Stats Cardille. HACS poistaa tiedostot ja kortin resurssin.
   - Jos asensit käsin: poista kansio `custom_components/vacuum_stats` ja tiedosto `www/vacuum-stats-card.js`. Poista myös resurssi kohdasta Asetukset → Kojelaudat → ⋮ → Resurssit.
4. Käynnistä Home Assistant uudelleen.

Home Assistantin tallentimen anturien pitkäaikaistilastot (historiakuvaajat) eivät poistu automaattisesti, kuten ei minkään integraation kohdalla. Jos haluat poistaa nekin, avaa Kehittäjätyökalut → **Tilastot**. Ne näkyvät siellä listattuina tilastoina, joita ei enää tarjota, ja **Korjaa ongelma** -painike poistaa ne.

Jos poistat koodin ennen merkintää, merkintä jää "ei ladattu" -tilaan tallennettuine tiedostoineen. Asenna integraatio silloin uudelleen ja poista merkintä, tai poista nuo kaksi tiedostoa käsin.
