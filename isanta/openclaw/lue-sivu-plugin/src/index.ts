// lue-sivu-plugin: OpenClaw-tyokalu "lue_sivu" (verkkotila vaihe 1).
//
// Agentti (Varjo) voi lukea yhden https-sivun tekstin. Tyokalu kutsuu VAIN kontin omaa hakusovitinta
// osoitteessa http://127.0.0.1:8899/sivu — ei koskaan suoraan internetiin. Hakusovitin tarkistaa, onko osoite
// erikseen sallittu (salli-lista), ja vasta sitten hakee sivun hakuvalittajan kautta (Tor + Mullvad). Jos osoitetta
// ei ole sallittu, sovitin palauttaa 403 {"error":"odottaa_vahvistusta"} eika sivua lueta.
//
// Turva: SOVITIN on kiintea literaali; osoitetta ei voi ohjata muualle parametrilla eika asetuksella. Tyokalu ei
// kayta tyotilaa (workspaceAccess: false) eika tunnuksia. Kaikki sallinta- ja verkkoraja on hakusovittimessa ja
// hakuvalittajassa, ei tassa.
import { defineToolPlugin } from "openclaw/plugin-sdk/tool-plugin";
import { Type } from "typebox";

const SOVITIN = "http://127.0.0.1:8899"; // vain kontin oma hakusovitin, ei muuta osoitetta
const AIKARAJA_MS = 60_000;              // sovittimen oma aikaraja on 50 s; tama on vara sen ylle
const MERKKEJA_MAX = 30_000;             // sama kuin hakuvalittajan siivotun tekstin raja

export default defineToolPlugin({
  id: "lue-sivu",
  name: "Lue sivu",
  description:
    "Lukee yhden verkkosivun tekstin kontin hakusovittimen kautta (Tor + Mullvad). Osoite pitaa olla erikseen sallittu.",
  tools: (tool) => [
    tool({
      name: "lue_sivu",
      label: "Lue sivu",
      description:
        "Hae yhden https-sivun siivottu teksti. Vain https. Jos osoitetta ei ole sallittu, kutsu palauttaa " +
        "virheen 'odottaa_vahvistusta' eika sivua lueta. Osoite ei voi osoittaa muualle kuin julkiseen https-sivuun.",
      optional: true,
      workspaceAccess: false,
      parameters: Type.Object({
        url: Type.String({ description: "Luettavan sivun https-osoite (vain https)." }),
      }),
      outputSchema: Type.Object(
        {
          teksti: Type.String({ description: "Sivun siivottu teksti." }),
          merkkeja: Type.Number({ description: "Tekstin pituus merkkeina." }),
          url: Type.Optional(Type.String({ description: "Lopullinen osoite uudelleenohjausten jalkeen." })),
          ohjauksia: Type.Optional(Type.Number({ description: "Seurattujen uudelleenohjausten maara." })),
          katkaistu: Type.Optional(Type.Boolean({ description: "Katkesiko teksti pituusrajaan." })),
          sisaltotyyppi: Type.Optional(Type.String({ description: "Sivun sisaltotyyppi." })),
        },
        { additionalProperties: false },
      ),
      async execute({ url }, _config, context) {
        if (typeof url !== "string" || !url.toLowerCase().startsWith("https://")) {
          throw new Error("vain https-osoite");
        }
        const ac = new AbortController();
        const ajastin = setTimeout(() => ac.abort(), AIKARAJA_MS);
        const kutsujanSignaali = (context as { signal?: AbortSignal } | undefined)?.signal;
        if (kutsujanSignaali) {
          if (kutsujanSignaali.aborted) ac.abort();
          else kutsujanSignaali.addEventListener("abort", () => ac.abort(), { once: true });
        }
        let v: Response;
        try {
          v = await fetch(SOVITIN + "/sivu?url=" + encodeURIComponent(url), {
            method: "GET",
            redirect: "error", // sovitin/valittaja hoitaa uudelleenohjaukset; tanne ei saa tulla ohjausta
            signal: ac.signal,
            headers: { Accept: "application/json" },
          });
        } catch {
          throw new Error("hakusovitin ei vastaa (127.0.0.1:8899)");
        } finally {
          clearTimeout(ajastin);
        }

        let data: unknown = null;
        try {
          data = await v.json();
        } catch {
          data = null;
        }
        const kentta = (nimi: string): unknown =>
          data && typeof data === "object" ? (data as Record<string, unknown>)[nimi] : undefined;

        if (v.status !== 200) {
          const virhe = kentta("error");
          const koodi = typeof virhe === "string" ? virhe : "virhe_" + v.status;
          if (koodi === "odottaa_vahvistusta") {
            throw new Error(
              "odottaa_vahvistusta: osoitetta ei ole viela sallittu, joten sivua ei luettu. " +
                "Osoite on lisattava sallittujen listalle ennen lukua.",
            );
          }
          throw new Error("sivunluku epaonnistui: " + koodi);
        }

        const teksti = kentta("teksti");
        if (typeof teksti !== "string") {
          throw new Error("hakusovittimen vastaus ei kelpaa");
        }
        const rajattu = teksti.slice(0, MERKKEJA_MAX);
        const tulos: Record<string, unknown> = { teksti: rajattu, merkkeja: rajattu.length };
        const loppuUrl = kentta("url");
        if (typeof loppuUrl === "string") tulos.url = loppuUrl;
        const ohjauksia = kentta("ohjauksia");
        if (typeof ohjauksia === "number") tulos.ohjauksia = ohjauksia;
        const katkaistu = kentta("katkaistu");
        if (typeof katkaistu === "boolean") tulos.katkaistu = katkaistu;
        const sisaltotyyppi = kentta("sisaltotyyppi");
        if (typeof sisaltotyyppi === "string") tulos.sisaltotyyppi = sisaltotyyppi;
        return tulos as {
          teksti: string;
          merkkeja: number;
          url?: string;
          ohjauksia?: number;
          katkaistu?: boolean;
          sisaltotyyppi?: string;
        };
      },
    }),
  ],
});
