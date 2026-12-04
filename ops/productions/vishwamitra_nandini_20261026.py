"""Owner production package (2026-10-26): "विश्वामित्र बनाम वसिष्ठ: नंदिनी के लिए महायुद्ध" — Valmiki Ramayana, Bala Kanda
sarga 51-56. Supplied by the owner to replace the autopilot's garbled "Kamadhenu and Vishwamitra / King Trishanku" topic;
imported verbatim like the Kapila series (16:9, painterly cinematic, 8 AI clips = the package's hero clips 1-8).

Every Hindi line is the package's own. Visuals condense each scene's direction into one frozen moment for a wide frame;
the 8 hero-clip scenes use the package's own clip prompts as their motion prompt. Character G (Vishwamitra in austerity)
is a declared life stage of the king (vishwamitra_middle_ascetic): drawn by aging the king's portrait so the eyes and
jawline carry over, as the package's continuity note asks. On-screen text overlays (scenes 39-40) and the package's
negative prompt are not supported by the renderer and are not carried.
"""
V = {"N": "edge:hi-IN-MadhurNeural@pitch=-4Hz,rate=-6%",       # narrator: warm, deep
     "VM": "edge:hi-IN-MadhurNeural@pitch=-14Hz,rate=-4%",     # Vishwamitra: deep baritone, commanding
     "VS": "edge:hi-IN-MadhurNeural@pitch=-22Hz,rate=-14%",    # Vasishta: aged, measured, unhurried
     "ND": "edge:hi-IN-SwaraNeural@pitch=+2Hz,rate=-8%",       # Nandini: soft, clear, dignified
     "CM": "edge:hi-IN-MadhurNeural@pitch=-6Hz,rate=+4%"}      # commander: urgent, disciplined

CHARACTERS = [
 {"id": "vishwamitra", "name": "King Vishwamitra", "aliases": ["Vishwamitra"],
  "description": "Male, 38 years old, warm medium-brown sun-kissed skin, broad angular face, strong jaw, prominent nose, "
                 "intense deep-brown eyes, long black hair tied in a warrior's topknot with a few loose strands, thick "
                 "carefully groomed black moustache and a short neat black beard, tall muscular athletic build, deep "
                 "crimson silk dhoti, antique-gold chest armour, royal blue sash, ornate gold armlets, leather sandals, "
                 "gold-and-ruby royal crown (removed inside the hermitage), ornate curved sword, longbow and quiver"},
 {"id": "vishwamitra_middle_ascetic", "name": "Vishwamitra in austerity", "age_of": "vishwamitra", "stage": "middle_ascetic",
  "aliases": ["Vishwamitra the ascetic"],
  "description": "Male, about 50 years old, the same angular face, eyes and jawline as King Vishwamitra, now leaner and "
                 "weathered, sun-darkened medium-brown skin, long unbound black hair with subtle grey strands, full dark "
                 "beard with early grey, simple ochre ascetic cloth, rudraksha beads, no armour, no crown, upright "
                 "meditative posture"},
 {"id": "vasishta", "name": "Sage Vasishta", "aliases": ["Vasishta", "Vasishtha", "Maharshi Vasishtha"],
  "description": "Male, 80 years old, warm medium-brown skin with natural age texture, long oval face, high forehead, "
                 "prominent nose, calm deep-set brown eyes, long silver-white hair flowing to the upper back, long full "
                 "white beard reaching the chest, lean upright build, ivory-white dhoti, pale saffron shawl, simple "
                 "rudraksha beads, sacred thread, three fine horizontal ash lines on the forehead, an aged dark-brown "
                 "wooden staff (Brahma-danda)"},
 {"id": "nandini_cow", "name": "Nandini (divine cow)", "aliases": ["Nandini", "Shabala"],
  "description": "Elegant white cow, realistic anatomy, healthy powerful frame, gentle dark eyes, soft pink-grey muzzle, "
                 "ivory-white gracefully curved horns, a small golden marking on the forehead, subtle luminous patterns "
                 "along the coat, soft golden aura, a delicate gold bell and a simple red-and-gold neck garland — "
                 "sacred and dignified, never a monster"},
 {"id": "commander", "name": "Royal Commander",
  "description": "Male, 42 years old, deep brown skin, weathered square face, thick black moustache, focused eyes, black "
                 "hair tied at the nape, bronze chest armour, dark maroon tunic, leather belt, iron helmet, long spear "
                 "and round shield"},
 {"id": "royal_army", "name": "Royal army soldiers", "aliases": ["royal army", "royal soldiers", "soldiers"],
  "description": "Ancient Indian royal soldiers in bronze armour with crimson-and-gold banners, spears, shields and bows"},
 {"id": "defenders_army", "name": "Divine defender army", "aliases": ["divine defender army", "divine defenders", "defenders"],
  "description": "Human-like supernatural Indian warriors emerging through golden dust and shafts of light, ancient bronze "
                 "and ochre armour, cloth wraps, shields, spears and bows, diverse dignified fierce faces, warm gold rim "
                 "light — not modern soldiers, not European knights"},
]

STAGE_SCENES = {"vishwamitra_middle_ascetic": [34, 35, 36, 37]}   # 1-based

CLIP = {  # the package's hero-clip prompts (scene: prompt)
 1: "16:9 widescreen painterly cinematic realism, ancient Indian epic setting, a powerful white divine cow with a subtle golden aura standing in the foreground of an ancient forest hermitage, an immense royal Indian army with crimson and gold banners halted in the distance, a proud dark-haired Indian king in antique gold armor and crimson silk looking toward the cow, moody overcast sky, volumetric shafts of light, natural animal anatomy, realistic human proportions, slow low-angle dolly toward the cow",
 16: "Epic mythological cinematic scene in an ancient Indian forest, a divine white cow radiating warm golden light as supernatural Indian warrior defenders emerge from swirling golden dust, ancient bronze and ochre armor, shields, bows and spears, an opposing royal army forming ranks in the background, wide symmetrical battlefield composition, atmospheric dust, no gore, slow crane rise",
 20: "Ancient Indian mythological battlefield, royal soldiers in bronze armor retreating in confusion as supernatural defenders advance in disciplined formations, dust clouds and abandoned shields, crimson royal banners moving in the wind, a dark-haired Indian king in crimson and antique gold standing in the middle distance, non-graphic, rising camera move revealing the battlefield",
 25: "Elderly Indian sage with long silver-white hair and full chest-length white beard, ivory dhoti, pale saffron shawl, rudraksha beads, holding a simple dark wooden sacred staff, standing motionless as a wave of celestial fire meets a subtle golden spiritual field and dissolves into glowing sparks, the dark-haired king in crimson and gold in the background, slow forward camera movement",
 28: "Elderly sage Vasishta holding a dark wooden Brahma-danda as a radiant celestial weapon dissolves into golden streams of light around him, dark-haired King Vishwamitra in crimson and gold standing opposite, storm-dark sky illuminated by divine radiance, strong silhouette composition, slow cinematic push-in",
 31: "Emotional close-up of King Vishwamitra, dark-haired Indian warrior with angular face and thick black moustache, crimson silk and antique gold armor, lowering his gaze after defeat, abandoned battlefield and a blurred wooden sacred staff behind, his expression changing from pride to humility, slow push-in",
 35: "Indian sage Vishwamitra in deep meditation in a remote ancient forest at sunrise, same angular face and dark eyes as the young warrior king but older and leaner, long black hair with subtle grey strands, full dark beard with grey, simple ochre ascetic cloth and rudraksha beads, hands resting in meditation, river and ancient stones, slow macro push-in then a gentle tilt to his peaceful face",
 37: "Wide painterly cinematic shot of Vishwamitra, an Indian ascetic in simple ochre robes, sitting in meditation on a forest rock at sunrise, long dark hair with grey strands and full beard, opening his eyes, distant mountain silhouettes, gentle mist, warm gold light through ancient trees, slow crane upward",
}

# (speaker, line, visual, cast, shot, camera, beat, emotion)
ROWS = [
 ("N", "एक गाय के लिए एक राजा ने अपना सब कुछ दाँव पर लगा दिया!",
  "Low-angle wide view: Nandini, a white divine cow with a soft golden aura, stands in the foreground before a small forest hermitage; behind her King Vishwamitra on horseback leads an immense halted royal army, crimson banners rippling under a darkening sky",
  ["nandini_cow", "vishwamitra", "royal_army"], "low_angle", "zoom_in", "hook", "mystery"),
 ("N", "यह कथा है राजा विश्वामित्र की—एक ऐसे योद्धा की, जिसे अपनी शक्ति पर अटूट विश्वास था।",
  "King Vishwamitra rides at the head of a magnificent royal procession along a forest road, sunlight on his antique-gold armour, the Royal Commander riding just behind with the soldiers",
  ["vishwamitra", "commander", "royal_army"], "low_angle", "pan_right", "story", "resolve"),
 ("N", "एक दिन उसका दल पहुँचा महर्षि वसिष्ठ के शांत आश्रम में।",
  "High wide view of Sage Vasishta's forest hermitage — flowering trees, deer, birds, modest thatched huts and sacred fire altars — with King Vishwamitra's enormous royal army arriving at its edge",
  ["vishwamitra", "vasishta", "royal_army"], "wide", "crane_up", "story", "calm"),
 ("VS", "राजन्, आश्रम में आपका स्वागत है। यहाँ अतिथि का सम्मान हमारा धर्म है।",
  "Sage Vasishta steps forward with joined palms to welcome King Vishwamitra, who has dismounted and returns a formal greeting, crown in hand; the Royal Commander stands a step behind",
  ["vasishta", "vishwamitra", "commander"], "medium", "zoom_in", "story", "respect"),
 ("N", "राजा और उसके विशाल दल का स्वागत करने के लिए ऋषि ने किसी राजभंडार का सहारा नहीं लिया।",
  "Over King Vishwamitra's shoulder: Sage Vasishta turns toward Nandini standing peacefully beneath a tree, a gentle golden shimmer in the air around her",
  ["vasishta", "nandini_cow", "vishwamitra"], "over_shoulder", "static", "story", "curiosity"),
 ("N", "नंदिनी की दिव्य शक्ति से देखते ही देखते भोजन की अद्भुत व्यवस्था हो गई।",
  "A divine feast appears in the hermitage: golden vessels of fresh fruits, grains, breads and traditional dishes laid out on leaf plates before amazed soldiers, Nandini glowing softly beside Sage Vasishta",
  ["nandini_cow", "vasishta", "royal_army"], "wide", "orbit", "story", "awe"),
 ("VM", "मुनिवर, आपके आश्रम में इतनी समृद्धि का रहस्य क्या है?",
  "Tight close-up of King Vishwamitra surveying the feast, his admiring expression turning calculating as he studies the cow",
  ["vishwamitra"], "close", "zoom_in", "twist", "curiosity"),
 ("VS", "राजन्, यह नंदिनी है। आश्रम के यज्ञ और अतिथि-सत्कार में इसकी सहायता अमूल्य है।",
  "Sage Vasishta rests a gentle hand near Nandini's neck; she stands calm, her gold bell catching the sunlight, as King Vishwamitra looks on",
  ["vasishta", "nandini_cow", "vishwamitra"], "medium", "tilt_up", "story", "reverence"),
 ("VM", "इस दिव्य गौ के बदले मैं आपको सौ गाँव और अपार धन दे सकता हूँ।",
  "King Vishwamitra gestures toward an open royal chest of gold and precious fabrics, offering them to Sage Vasishta, with Nandini beside the sage",
  ["vishwamitra", "vasishta", "nandini_cow"], "medium", "pan_right", "story", "tension"),
 ("VS", "धन से सब कुछ नहीं मिलता, राजन्। नंदिनी इस आश्रम की आत्मा है।",
  "Over King Vishwamitra's shoulder: Sage Vasishta stays composed as the gold chest glitters in the foreground",
  ["vasishta", "vishwamitra"], "over_shoulder", "zoom_in", "story", "resolve"),
 ("N", "राजा को लगा कि उसकी शक्ति के सामने कोई इच्छा अस्वीकार नहीं की जा सकती।",
  "King Vishwamitra's fingers tighten around his sword hilt, his face hardening; behind him the Royal Commander and soldiers exchange uneasy glances",
  ["vishwamitra", "commander", "royal_army"], "close", "tilt_up", "story", "tension"),
 ("VM", "यदि यह गौ किसी मूल्य पर नहीं मिल सकती, तो मेरे साथ चलेगी!",
  "King Vishwamitra points at Nandini as two royal soldiers step forward hesitantly; Sage Vasishta stands beside the cow",
  ["vishwamitra", "nandini_cow", "vasishta", "royal_army"], "wide", "zoom_in", "climax", "tension"),
 ("ND", "गुरुदेव, क्या मैं आपके आश्रम और धर्म की रक्षा करूँ?",
  "Nandini turns her head toward Sage Vasishta, her dark eyes expressive but natural, her golden aura growing a little brighter",
  ["nandini_cow", "vasishta"], "close", "zoom_in", "story", "concern"),
 ("VS", "वत्से, अन्याय से अपनी रक्षा करो; निर्दोषों को हानि न पहुँचने देना।",
  "Sage Vasishta raises one hand in blessing over Nandini, who stands firm as the leaves around them begin to stir",
  ["vasishta", "nandini_cow"], "medium", "orbit", "story", "blessing"),
 ("N", "नंदिनी ने अपनी दिव्य शक्ति का आह्वान किया। वन में प्रकाश की लहर दौड़ गई।",
  "Golden light ripples outward from Nandini; dust and leaves spiral through shafts of sunlight and the silhouettes of the divine defender army begin to form in the radiance",
  ["nandini_cow", "defenders_army"], "low_angle", "zoom_out", "twist", "awe"),
 ("N", "उसके आह्वान से दिव्य रक्षक प्रकट हुए और राजसेना के सामने डटकर खड़े हो गए।",
  "Epic symmetrical wide view: rows of the divine defender army stand in golden dust with bows, spears and shields, facing the royal army's ranks; the Royal Commander and King Vishwamitra at the front of the royal side",
  ["defenders_army", "royal_army", "commander", "vishwamitra"], "wide", "crane_up", "action", "awe"),
 ("N", "रणभेरी गूँजी। धनुष उठे, ढालें टकराईं और वनभूमि युद्धभूमि बन गई।",
  "The royal army and the divine defender army clash in the forest: arrows crossing overhead, shields meeting, dust rising — controlled choreography, no injury",
  ["royal_army", "defenders_army"], "wide", "pan_left", "action", "tension"),
 ("CM", "महाराज, हमारे सैनिक पीछे हट रहे हैं! उनकी पंक्तियाँ टूट रही हैं!",
  "The Royal Commander shields his face from flying dust as he turns to King Vishwamitra, royal soldiers falling back behind them",
  ["commander", "vishwamitra", "royal_army"], "medium", "static", "action", "anxiety"),
 ("VM", "पीछे मत हटो! अपनी पूरी शक्ति से मोर्चा संभालो!",
  "King Vishwamitra raises his drawn sword and signals the royal army to rally, banners whipping across the frame, the Royal Commander beside him",
  ["vishwamitra", "commander", "royal_army"], "low_angle", "zoom_in", "action", "resolve"),
 ("N", "लेकिन दिव्य शक्ति के सामने उसका विशाल सैन्यबल टिक न सका।",
  "Very wide battlefield: the royal army's formations collapse in disarray as the divine defender army advances, soldiers dropping weapons, dust filling the air, King Vishwamitra standing in the middle distance",
  ["royal_army", "defenders_army", "vishwamitra"], "wide", "crane_up", "climax", "tension"),
 ("N", "जिस सेना पर उसे गर्व था, वही उसकी आँखों के सामने बिखर चुकी थी।",
  "King Vishwamitra stands alone in silhouette amid scattered shields and abandoned banners; far behind him Nandini stands beside Sage Vasishta",
  ["vishwamitra", "vasishta", "nandini_cow"], "wide", "zoom_out", "story", "emotional"),
 ("VM", "ऋषिवर, अब मैं स्वयं आपके सामने अपनी शक्ति सिद्ध करूँगा!",
  "King Vishwamitra raises his bow toward Sage Vasishta, who steps forward calmly holding his plain wooden staff",
  ["vishwamitra", "vasishta"], "medium", "static", "climax", "tension"),
 ("VS", "राजन्, युद्ध का निर्णय शस्त्रों की संख्या से ही नहीं होता।",
  "Extreme close-up: Sage Vasishta's hand on his aged wooden staff resting upright on the earth, fine golden particles gathering near its tip",
  ["vasishta"], "extreme_close", "tilt_up", "story", "wisdom"),
 ("N", "क्रोध में विश्वामित्र ने अग्नि-अस्त्र का आह्वान किया। ज्वालाएँ आकाश की ओर उठीं।",
  "King Vishwamitra draws back a luminous arrow, flames spiralling around its tip, aimed at Sage Vasishta in the distance",
  ["vishwamitra", "vasishta"], "close", "dolly_follow", "action", "tension"),
 ("N", "वसिष्ठ ने ब्रह्मदंड उठाया। अग्नि की प्रचंड लहर उसके सामने शांत पड़ गई।",
  "Low-angle hero view: Sage Vasishta holds his wooden staff steady as a wave of fire meets a subtle golden field before him and dissolves into harmless sparks; King Vishwamitra in the background",
  ["vasishta", "vishwamitra"], "low_angle", "zoom_in", "twist", "awe"),
 ("N", "विश्वामित्र ने एक के बाद एक दिव्य अस्त्र चलाए, पर हर वार निष्फल होता गया।",
  "Distinct energy forms — wind, lightning and blazing light — loosed by King Vishwamitra fade against the radiance of Sage Vasishta's staff",
  ["vishwamitra", "vasishta"], "wide", "orbit", "action", "tension"),
 ("N", "अंततः राजा ने ब्रह्मास्त्र का आह्वान किया—उसकी अंतिम और सबसे प्रचंड चुनौती।",
  "The sky darkens as a vast radiant celestial weapon gathers above King Vishwamitra, harsh light on his crimson silk; Sage Vasishta stands far across the field",
  ["vishwamitra", "vasishta"], "wide", "orbit", "climax", "anxiety"),
 ("N", "वसिष्ठ का ब्रह्मदंड उस दिव्य अस्त्र को भी अपने तेज में समेटने लगा।",
  "The celestial weapon dissolves into streams of golden light flowing into Sage Vasishta's staff as he stands motionless; King Vishwamitra opposite, the whole field glowing",
  ["vasishta", "vishwamitra"], "wide", "zoom_in", "climax", "awe"),
 ("N", "युद्धभूमि पर मौन छा गया। राजा के पास अब कोई उत्तर नहीं था।",
  "Close-up of King Vishwamitra's eyes as he lowers his bow, smoke and golden particles drifting past",
  ["vishwamitra"], "close", "zoom_in", "story", "realization"),
 ("VS", "क्षत्रबल महान है, राजन्; किंतु तप से अर्जित ब्रह्मतेज की शक्ति भिन्न है।",
  "Sage Vasishta lowers his staff, his face grave rather than triumphant, as King Vishwamitra listens in silence",
  ["vasishta", "vishwamitra"], "medium", "static", "story", "wisdom"),
 ("VM", "आज समझा कि मेरी विजय की सीमा है। मुझे स्वयं को बदलना होगा।",
  "Close-up of King Vishwamitra looking from the sword in his hand toward the plain staff, his shoulders slowly relaxing",
  ["vishwamitra"], "close", "tilt_up", "story", "realization"),
 ("N", "पराजय ने उसका अंत नहीं किया। उसी क्षण उसने अपने भीतर एक नई यात्रा आरंभ की।",
  "Seen from behind, King Vishwamitra leaves his sword on the earth and walks into the trees, away from his abandoned royal banners",
  ["vishwamitra"], "wide", "dolly_follow", "story", "resolve"),
 ("N", "राजसत्ता और शस्त्रों से आगे, वह ऐसी शक्ति की खोज में निकल पड़ा जो भीतर से जन्म लेती है।",
  "Close-up of a gold-and-ruby crown and a curved sword lying abandoned on the forest floor, a dawn-lit forest path beyond",
  [], "close", "zoom_out", "story", "release"),
 ("N", "वन की नीरवता में उसने तपस्या आरंभ की। समय बीता, ऋतुएँ बदलीं, संकल्प अडिग रहा।",
  "Vishwamitra sits in meditation on a rock beside a forest river, falling leaves and passing rain around him, sunlight moving across the stones",
  ["vishwamitra"], "wide", "static", "story", "resolve"),
 ("N", "जिस हाथ ने कभी शस्त्र उठाए थे, वही अब संयम और साधना में स्थिर हो गया।",
  "Close-up of Vishwamitra's hands resting in meditation, then his peaceful face, the forest alive around him",
  ["vishwamitra"], "close", "tilt_up", "story", "peace"),
 ("N", "नंदिनी को पाने की इच्छा ने उसे पराजित किया; उसी पराजय ने उसे स्वयं को पाने का मार्ग दिखाया।",
  "Vishwamitra's meditating face in soft light, a faint dreamlike memory of the hermitage tree behind him",
  ["vishwamitra"], "close", "zoom_in", "story", "realization"),
 ("N", "उसकी यात्रा अभी समाप्त नहीं हुई थी। उसे अपने अहंकार से भी बड़ी परीक्षा देनी थी।",
  "Vishwamitra opens his eyes at sunrise on his forest rock, mountains revealed beyond the trees",
  ["vishwamitra"], "medium", "crane_up", "story", "hope"),
 ("N", "एक राजा की हार, एक साधक की पहली विजय बन गई।",
  "Symmetrical wide view of the peaceful hermitage: Nandini stands beside Sage Vasishta beneath the tree in warm light",
  ["nandini_cow", "vasishta"], "wide", "zoom_out", "lesson", "peace"),
 ("N", "पहली सीख—अहंकार शक्ति को कमजोरी बना देता है। दूसरी—सच्ची महानता दूसरों को जीतने में नहीं, स्वयं पर विजय पाने में है।",
  "A lotus opening in soft morning light on still water, a laid-down sword dissolving into its reflection",
  [], "close", "static", "lesson", "wisdom"),
 ("N", "आपके विचार में सच्ची शक्ति क्या है—शस्त्र, सत्ता या आत्मसंयम? अपनी राय लिखिए।",
  "Split composition at dawn: a royal sword on one side and a plain wooden sage's staff on the other, warm light between them",
  [], "wide", "zoom_in", "lesson", "contemplation"),
]

TITLE_HI = "विश्वामित्र बनाम वसिष्ठ: नंदिनी के लिए महायुद्ध"
TITLE_EN = "Vishwamitra vs Vasishta: The Battle for Nandini"
THUMB = "राजा की सबसे बड़ी हार!"
DESCRIPTION = """क्या एक महान राजा की पूरी सेना एक ऋषि की आध्यात्मिक शक्ति के सामने हार सकती है?

यह है राजा विश्वामित्र, महर्षि वसिष्ठ और दिव्य गौ नंदिनी की अद्भुत कथा—एक ऐसी घटना जिसने एक विजयी सम्राट को अपनी शक्ति की सीमाओं का सामना करने पर विवश कर दिया।

जब विश्वामित्र वसिष्ठ के आश्रम पहुँचते हैं, तो दिव्य गौ की अद्भुत शक्ति देखकर उसे पाने की इच्छा उनके मन में जन्म लेती है। धन और वैभव का प्रस्ताव अस्वीकार होने पर वे बल का प्रयोग करते हैं। लेकिन आगे जो होता है, वह उनकी पूरी सोच बदल देता है।

यह कहानी केवल एक युद्ध की नहीं, बल्कि अहंकार, धर्म, आत्मसंयम और आंतरिक परिवर्तन की है।

इस कथा से मिलने वाली सीख:
- अहंकार शक्ति को कमजोरी में बदल सकता है।
- सच्ची महानता दूसरों पर विजय पाने से नहीं, स्वयं पर विजय पाने से आती है।

स्रोत एवं संदर्भ: वाल्मीकि रामायण, बालकाण्ड, सर्ग 51–56। इस कथा के विभिन्न रूपों में दिव्य गौ के नाम और कुछ विवरण अलग मिल सकते हैं। यह वीडियो एक सिनेमाई पुनर्कथन है, जिसमें संवाद और दृश्यात्मक प्रस्तुति रचनात्मक रूप से तैयार की गई है।

#Vishwamitra #Vasishta #Nandini #IndianMythology #Ramayana #HindiStories #SanatanStories #Mythology"""
SOURCE = ("Valmiki Ramayana, Bala Kanda, sarga 51-56: King Vishwamitra visits Sage Vasishtha's hermitage, is feasted through "
          "the wish-fulfilling cow Shabala (Nandini), offers wealth for her and is refused, takes her by force; she produces "
          "warriors who rout his army; his celestial weapons, even the Brahmastra, are swallowed by Vasishtha's Brahma-danda; "
          "he declares Brahma-tejas greater than Kshatra-bala and turns to austerity.")
