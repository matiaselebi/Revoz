# Changelog

**[English](#english) · [Español](#español)**

---

## English

### 0.4.0 - More games

- **Wwise, FMOD and CRI** (unencrypted): the **Extract** button now also takes this audio out to `<game>/Revoz` as WAV,
  using [vgmstream](https://github.com/vgmstream/vgmstream), which is included in Revoz. FMOD banks hidden inside Unity
  files are found too. Installing the translation back into these formats comes later.
- New `THIRD_PARTY_NOTICES.md` listing the third-party software inside the `.exe` and its licenses.
- **Packages with WAVs inside** that Revoz didn't know (e.g. Marc Ecko's Getting Up `.rpe`) are detected and extracted,
  with each clip's name and grouped by character.
- **Install back inside packages**: each clip is replaced in the same place and at the same size, so the game's package
  keeps working. Works for WAVs inside packages (PCM, IMA/MS ADPCM), uncompressed FMOD and uncompressed Wwise.
  Compressed Wwise/FMOD (Vorbis, Opus) can be extracted and translated but not installed yet.
- **Another folder for extracted clips** (for example, another drive): "Choose another folder…" when extracting.
  What was already extracted is moved there and the project keeps working.
- When you open a project, the clips you **extracted later** are added to it (your translations stay as they were),
  and a **Project folder** button shows where it's saved.
- Licenses: the `.exe` includes the GPL and LGPL texts and states that, as a whole, it's distributed under the GPL-3.0
  (because of FFmpeg's x264/x265); Revoz's code stays MIT. Where to get every component's source is listed.
- Unreal 5 **Bink Audio** sounds are extracted too (header from the `.uasset`, audio from the `.ubulk`).
- The library analysis is about 10 times faster (a whole library in a few seconds): each folder is analyzed once
  even if several games share it, files are read in parallel and non-audio files aren't opened.
- The library icon (✓, !, X) now depends on whether Revoz can read or extract the **important** formats; videos,
  music and engine files don't count (they show as "not essential" in the Dialogue box).
- **Unreal Engine 4 and 5** packages without encryption (`.pak`, IoStore `.utoc`): Wwise, Ogg and WAV audio is
  extracted. Oodle-compressed data (Epic's private compression) is read only if there's an `oo2core_*_win64.dll`
  on the PC (some games and Unreal Engine include it); Revoz doesn't ship it.
- **Repack and install** button (replaces Install): it also installs the clips you edited in `<game>/Revoz`, and asks
  whether to keep a copy of the originals (in Revoz or a folder you choose) or overwrite them, with a warning.
- **OpenAI voices** (gpt-4o-mini-tts, same key as for translating) and the per-track **instructions reach the voice**
  (accent, tone, emotion) with OpenAI and ElevenLabs.
- **Godot** games (`.pck`, or inside the `.exe`): the audio is extracted with its original names and the translation
  is installed back by rebuilding the `.pck`.
- Fix: installed Ogg voices said they were shorter than they are (a game could cut them).
- **Assassin's Creed 1** (`.forge`): the voices are extracted in the game's language (Spanish, English…), and the
  translated voice can be installed back for the ones stored whole (about 4 out of 10; extract again to see which).
- **CRI CPK** packages (`.cpk`: many Japanese games): the audio inside is extracted, ADX and HCA as WAV.
- **GameMaker** games (`data.win`, `audiogroup*.dat`: Undertale and many indies): clips are extracted with their names
  and the translation is installed back. **Bink** videos (`.bik`): the cinematic audio is extracted to translate it.
- The game page has a single **Dialogue** box (formats, Extract, Add plugin); the Compatibility box is gone.
- **Instructions for the AI per track**: under the player you can write things like "with a Cordoba accent, very
  laid-back" or "make it sound angry" for the track you're listening to or the checked ones; they're added to your AI's
  prompt and those tracks are translated again.
- **Any language or accent**: 44 languages in the list (including Swahili, Yoruba, Zulu, Amharic, Guarani, Quechua,
  Rioplatense and Mexican Spanish) plus "Another language or accent…" to type any one by hand.
- **Voices the game already has**: Revoz looks at the audio file names (`sounds_spa.pck`, `StreamedSoundsspa.forge`…) and
  tells you on the game page when the game already includes voices in your language, also for games outside Steam.
- **CRI AFS** (`.afs`, Sega games like Jet Set Radio): audio is extracted and the translation is installed by rebuilding
  the package (with a backup). Encrypted FMOD banks are now shown as encrypted, and game videos (`.ogv`, `.bik`…) are no
  longer taken as voice lines.
- **More formats**: Ren'Py visual novels (`.rpa`), id Tech games (`.pk3`, `.pk4`: Quake 3, Doom 3, Call of Duty 1-2),
  Quake 1-2 (`.pak`) and Microsoft XACT (`.xwb`). Ren'Py translations install as loose files in `game/` and id Tech ones
  in an extra `zzz_revoz` package, so the original packages are never touched.
- **Covers**: games the Steam store doesn't list anymore are found through Wikidata (free, no account); landscape
  covers are shown whole instead of stretched; the game's main `.exe` is picked by name. The window shows the app icon.
- **Library**: folders like `C:\Games` or `D:\Juegos` are added automatically, game names are cleaned up
  ("Jet-Set-Radio-SteamRIP.com" → "Jet Set Radio"), and games outside the stores get their cover from Steam (or their
  `.exe` icon). Adding a game by its `.exe` inside `Bin`/`Binaries` uses the game's main folder.
- **Fixes**: several games are analyzed at once and an error in one doesn't stop the rest; errors are saved to
  `%APPDATA%\Revoz\revoz.log`; each plugin has its own **Remove** button; **Create template** asks for a name first;
  no "MANUAL" or "FOLDER" tag on covers.
- **Unity games**: every AudioClip is extracted with its real name (with [UnityPy](https://github.com/K0lb3/UnityPy)), and
  the translation is installed back by saving the Unity file again, with a backup of the original.

### 0.3.0 - Translate, voice and install

**Translate**
- Local, free transcription of the game's voices (Whisper) and translation with the AI you choose: OpenAI, Anthropic,
  Google Gemini, Mistral, DeepSeek, xAI, Groq, Cohere, OpenRouter, DeepL, Google Translate, or **Ollama** (free, on your PC).
- Glossary, per-character context, cache (never pay twice for the same line), spending limit, test mode, pause and resume.
- Clear error messages from each AI service, and a cheap, current model picked by default.
- Tracks screen: play each line, choose which ones to translate, translate only part of a clip (From / To) and a player
  with the waveform.

**Voice**
- Translated voice with Windows voices (free), one voice per character, automatic default voice, "Spread voices" button
  and pronunciation dictionary.
- The new voice is fitted to the original's length without changing its pitch, in the same format as the game's audio.

**Install into the game**
- **Install into the game** and **Restore original** buttons: every original is backed up outside the game folder first,
  the new audio is written in the game's own format (WAV 8/16-bit, OGG, MP3, FLAC, Opus), and if anything fails halfway
  the changes are rolled back. Revoz notices when a store update replaces those files.
- The game page tells you when the game already has **official voices** in your language on Steam.

**Game formats**
- New **Dialogue** box on each game page: audio format, folder, and whether Revoz reads it, can extract it, needs a plugin
  or it's encrypted. Detects Wwise, FMOD, CRI, Unity, Godot, Unreal, RAGE, Valve and Ubisoft formats.
- Built-in reader for **Valve `.vpk`** packages: an **Extract** button takes the voices out to `<game>/Revoz`.
  Source 1 games install the translation into `custom/` without touching the original package.

**Notes**
- Revoz never decrypts protected files and doesn't include or download game files.
- If a game has an online mode with anti-cheat, use translations for offline play only.

### 0.2.0 - Interface and foundation

- Game library (Steam, Epic, GOG, manual games and folders) with automatic audio analysis.
- Plugins for games, AI services, themes and interface languages; API keys in the Windows secure store.
- Translation screen, local profile, themes, and the interface in Spanish, English, Portuguese and Chinese.

---

## Español

### 0.4.0 - Más juegos

- **Wwise, FMOD y CRI** (sin cifrar): el botón **Extraer** ahora también saca este audio a `<juego>/Revoz` en WAV, con
  [vgmstream](https://github.com/vgmstream/vgmstream), que viene incluido en Revoz. También encuentra los bancos de FMOD
  escondidos dentro de archivos de Unity. Instalar la traducción de vuelta en estos formatos viene después.
- Nuevo `THIRD_PARTY_NOTICES.md` con el software de terceros que trae el `.exe` y sus licencias.
- **Paquetes con WAV adentro** que Revoz no conocía (ej. los `.rpe` de Marc Ecko's Getting Up): se detectan y se extraen,
  con el nombre de cada audio y agrupados por personaje.
- **Instalar de vuelta dentro de paquetes**: cada audio se reemplaza en el mismo lugar y con el mismo tamaño, así el
  paquete del juego sigue andando. Sirve para WAV dentro de paquetes (PCM, IMA/MS ADPCM), FMOD y Wwise sin comprimir.
  Wwise/FMOD comprimidos (Vorbis, Opus) se pueden extraer y traducir, pero todavía no instalar.
- **Otra carpeta para los audios extraídos** (por ejemplo, otro disco): "Elegir otra carpeta…" al extraer. Lo ya
  extraído se mueve ahí y el proyecto sigue funcionando.
- Al abrir un proyecto se suman los audios que **extrajiste después** (tus traducciones quedan como estaban), y un
  botón **Carpeta del proyecto** muestra dónde se guarda.
- Licencias: el `.exe` trae los textos de GPL y LGPL y aclara que, como conjunto, se distribuye bajo la GPL-3.0
  (por x264/x265 de FFmpeg); el código de Revoz sigue siendo MIT. Se indica dónde está el código de cada componente.
- También se extraen los sonidos **Bink Audio** de Unreal 5 (la cabecera del `.uasset`, el audio del `.ubulk`).
- El análisis de la biblioteca es unas 10 veces más rápido (toda la biblioteca en pocos segundos): cada carpeta se
  analiza una vez aunque la compartan varios juegos, se leen varios archivos a la vez y no se abren los que no son audio.
- El ícono de la biblioteca (✓, !, X) ahora depende de si Revoz puede leer o extraer los formatos **importantes**;
  videos, música y archivos del motor no cuentan (aparecen como "no imprescindible" en Diálogos).
- Paquetes de **Unreal Engine 4 y 5** sin cifrar (`.pak`, IoStore `.utoc`): se extrae el audio Wwise, Ogg y WAV.
  Lo comprimido con Oodle (la compresión privada de Epic) se lee solo si hay una `oo2core_*_win64.dll` en la
  PC (la traen algunos juegos y Unreal Engine); Revoz no la incluye.
- Botón **Reempaquetar e instalar** (reemplaza a Instalar): también instala los audios que editaste en `<juego>/Revoz`,
  y pregunta si guardar una copia de los originales (en Revoz o en la carpeta que elijas) o pisarlos, con un aviso.
- **Voces de OpenAI** (gpt-4o-mini-tts, con la misma clave que para traducir) y las **indicaciones de cada pista llegan
  a la voz** (acento, tono, emoción) con OpenAI y ElevenLabs.
- Juegos de **Godot** (`.pck`, o dentro del `.exe`): se extrae el audio con sus nombres originales y la traducción
  se instala de vuelta rearmando el `.pck`.
- Arreglo: las voces Ogg instaladas decían durar menos de lo que duran (un juego podía cortarlas).
- **Assassin's Creed 1** (`.forge`): se extraen las voces en el idioma del juego (español, inglés…), y la voz
  traducida se puede instalar en las que están guardadas enteras (unas 4 de cada 10; hay que volver a extraer).
- Paquetes **CRI CPK** (`.cpk`: muchos juegos japoneses): se extrae el audio de adentro, los ADX y HCA como WAV.
- Juegos de **GameMaker** (`data.win`, `audiogroup*.dat`: Undertale y muchos indies): se extraen los audios con su
  nombre y la traducción se instala de vuelta. Videos **Bink** (`.bik`): se saca el audio de las cinemáticas para traducirlo.
- La página del juego tiene un solo cuadro **Diálogos** (formatos, Extraer, Agregar plugin); el cuadro Compatibilidad ya no está.
- **Indicaciones para la IA en cada pista**: debajo del reproductor podés escribir, por ejemplo, "con acento cordobés,
  bien canchero" o "que suene enojado" para la pista que estás escuchando o las elegidas; se suman al prompt de tu IA
  y esas pistas se vuelven a traducir.
- **Cualquier idioma o acento**: 44 idiomas en la lista (entre ellos suajili, yoruba, zulú, amárico, guaraní, quechua,
  español rioplatense y mexicano) y "Otro idioma o acento…" para escribir cualquiera a mano.
- **Voces que ya trae el juego**: Revoz mira los nombres de los archivos de audio (`sounds_spa.pck`,
  `StreamedSoundsspa.forge`…) y avisa en la página del juego si ya trae voces en tu idioma, también fuera de Steam.
- **CRI AFS** (`.afs`, juegos de Sega como Jet Set Radio): se extrae el audio y la traducción se instala rearmando el
  paquete (con copia del original). Los bancos de FMOD cifrados ahora aparecen como cifrados, y los videos del juego
  (`.ogv`, `.bik`…) ya no se toman como líneas de voz.
- **Más formatos**: novelas visuales de Ren'Py (`.rpa`), juegos id Tech (`.pk3`, `.pk4`: Quake 3, Doom 3, Call of Duty
  1-2), Quake 1-2 (`.pak`) y XACT de Microsoft (`.xwb`). En Ren'Py la traducción se instala como archivo suelto en `game/`
  y en id Tech en un paquete extra `zzz_revoz`, así los paquetes originales nunca se tocan.
- **Carátulas**: los juegos que ya no están en la tienda de Steam se encuentran con Wikidata (libre, sin cuenta); las
  carátulas horizontales se ven enteras en vez de estiradas; el `.exe` del juego se elige por el nombre. La ventana
  muestra el ícono de la app.
- **Biblioteca**: las carpetas como `C:\Games` o `D:\Juegos` se agregan solas, los nombres se limpian
  ("Jet-Set-Radio-SteamRIP.com" → "Jet Set Radio") y los juegos que no son de una tienda toman su carátula de Steam
  (o el ícono de su `.exe`). Agregar un juego por un `.exe` que está en `Bin`/`Binaries` usa la carpeta principal del juego.
- **Arreglos**: se analizan varios juegos a la vez y un error en uno no frena a los demás; los errores quedan en
  `%APPDATA%\Revoz\revoz.log`; cada plugin tiene su botón **Quitar**; **Crear plantilla** pide el nombre antes;
  sin la etiqueta "MANUAL" ni "CARPETA" en las carátulas.
- **Juegos de Unity**: cada AudioClip se extrae con su nombre real (con [UnityPy](https://github.com/K0lb3/UnityPy)), y la
  traducción se instala volviendo a guardar el archivo de Unity, con copia del original.

### 0.3.0 - Traducir, poner voz e instalar

**Traducir**
- Transcripción local y gratis de las voces del juego (Whisper) y traducción con la IA que elijas: OpenAI, Anthropic,
  Google Gemini, Mistral, DeepSeek, xAI, Groq, Cohere, OpenRouter, DeepL, Google Translate, u **Ollama** (gratis, en tu PC).
- Glosario, contexto por personaje, caché (nunca pagar dos veces la misma línea), límite de gasto, modo prueba, pausar y seguir.
- Mensajes de error claros de cada servicio de IA, y un modelo barato y actual elegido por defecto.
- Pantalla de pistas: escuchar cada línea, elegir cuáles traducir, traducir solo una parte (Desde / Hasta) y un reproductor
  con la forma de onda.

**Voz**
- Voz traducida con las voces de Windows (gratis), una voz por personaje, voz por defecto automática, botón "Repartir voces"
  y diccionario de pronunciación.
- La voz nueva se ajusta al largo del original sin cambiar el tono, en el mismo formato que el audio del juego.

**Instalar en el juego**
- Botones **Instalar en el juego** y **Restaurar original**: primero se guarda una copia de cada original fuera de la
  carpeta del juego, el audio nuevo se escribe en el formato del juego (WAV 8/16 bits, OGG, MP3, FLAC, Opus), y si algo
  falla a mitad de camino se deshace. Revoz se da cuenta si una actualización de la tienda cambia esos archivos.
- La página del juego avisa si el juego ya tiene **voces oficiales** en tu idioma en Steam.

**Formatos de juegos**
- Nuevo cuadro **Diálogos** en la página de cada juego: formato del audio, carpeta, y si Revoz lo lee, lo puede extraer,
  necesita un plugin o está cifrado. Detecta formatos de Wwise, FMOD, CRI, Unity, Godot, Unreal, RAGE, Valve y Ubisoft.
- Lector incluido para paquetes **Valve `.vpk`**: un botón **Extraer** saca las voces a `<juego>/Revoz`.
  En los juegos Source 1 la traducción se instala en `custom/` sin tocar el paquete original.

**Notas**
- Revoz nunca descifra archivos protegidos y no incluye ni descarga archivos de juegos.
- Si un juego tiene modo online con anticheat, usá las traducciones solo para jugar offline.

### 0.2.0 - Interfaz y base

- Biblioteca de juegos (Steam, Epic, GOG, juegos manuales y carpetas) con análisis automático del audio.
- Plugins de juegos, servicios de IA, temas e idiomas de la interfaz; API keys en el almacén seguro de Windows.
- Pantalla de traducción, perfil local, temas, e interfaz en español, inglés, portugués y chino.
