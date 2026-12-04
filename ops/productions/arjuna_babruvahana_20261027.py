"""Owner production package (2026-10-27): "अर्जुन बनाम बभ्रुवाहन" — Mahabharata, Ashvamedhika Parva (Arjuna and
Babruvahana's duel, Ulupi's Sanjivani gem, the Vasus' curse). Replaces the autopilot's garbled "Arjuna vs Babruvahana:
The Ultimate Sacrifice" (seven Chiranjivis, a son unaware of his father — not the source).

The package gives the narration as 8 prose sections and a separate 36-shot storyboard; every Hindi sentence is kept,
in order, and placed on the shot it describes (a spoken line gets its own scene, as in the Kapila import). Visuals
condense each storyboard shot into one frozen moment. 10 AI clips (the package marks 19; the channel standard is 8-10,
the package itself says 8-10): the hook fall, Ulupi's reveal, the chariot, first exchange, shoulder hit, the final clash
(package prompt 4), Arjuna falls, the gem (package prompt 5), the embrace, the reunion. The title card (shot 3) and
on-screen texts are not rendered as text.

Arjuna is a declared life stage (arjuna_adult, ~48, the package's bible) of the standard-library Arjuna, drawn by aging
the library portrait so he stays the channel's same Arjuna. Bhishma is the standard-library Bhishma (flashback).
"""
V = {"N": "edge:hi-IN-MadhurNeural@pitch=-4Hz,rate=-6%",     # narrator
     "AR": "edge:hi-IN-MadhurNeural@pitch=-12Hz,rate=-6%",   # Arjuna: mature, firm
     "BB": "edge:hi-IN-MadhurNeural@pitch=+2Hz,rate=-4%",    # Babruvahana: young, earnest
     "UL": "edge:hi-IN-SwaraNeural@pitch=-4Hz,rate=-10%",    # Ulupi: calm, mysterious
     "CH": "edge:hi-IN-SwaraNeural@pitch=-8Hz,rate=-12%"}    # Chitrangada: mature, grieving

CHARACTERS = [
 {"id": "arjuna", "name": "Arjuna", "library_id": "std_arjuna"},   # description and portrait from the library at import
 {"id": "arjuna_adult", "name": "Arjuna (Ashvamedha campaign)", "age_of": "arjuna", "stage": "adult",
  "description": "Male, 48 years old, medium wheat-brown Indian skin, long oval face, defined jaw, straight nose, intense "
                 "deep-set dark eyes, black slightly wavy shoulder-length hair tied back for battle, neat light stubble "
                 "(no full beard), tall seasoned warrior build (not a bodybuilder), deep navy-blue and antique-gold royal "
                 "war garment, bronze-gold ancient Indian armour with restrained engraving on chest and shoulders, simple "
                 "gold armlets and earrings, waist sash, the Gandiva bow and a full quiver"},
 {"id": "babruvahana", "name": "King Babruvahana", "aliases": ["Babruvahana"], "library_id": "3d70865314294add",
  "description": "Male, 25 years old, medium to deep wheat-brown skin, youthful oval face, clear cheekbones, firm chin, "
                 "expressive dark eyes, thick black hair tied back with a few strands near the forehead, a light groomed "
                 "moustache and very light stubble, lean athletic archer's build, deep emerald-green, antique-gold and "
                 "maroon royal costume, light green-and-gold ancient armour, a medium-height crown of the young king of "
                 "Manipura, bow and quiver; his battle standard bears a golden lion"},
 {"id": "ulupi", "name": "Ulupi", "aliases": ["Naga princess Ulupi"],
  "description": "Female, 32 years old, light-medium wheat-brown skin, oval face, sharp intelligent dark eyes, clear "
                 "eyebrows, long thick black hair in a refined updo with a few loose strands, deep teal, emerald and gold "
                 "regal costume, serpent-motif gold jewellery and a small serpent-inspired crown, a subtle ornament on the "
                 "forehead; a fully human woman — serpent motifs only in her jewellery; calm, wise, mysterious"},
 {"id": "chitrangada", "name": "Queen Chitrangada", "aliases": ["Chitrangada"], "library_id": "dcaba6d2879b4d96",
  "description": "Female, 42 years old, medium wheat-brown skin, mature beautiful face, expressive eyes, clear jawline, "
                 "long black hair in a neat royal bun, deep maroon, red and antique-gold royal sari, restrained gold "
                 "jewellery of the Manipura court; dignified, maternal, grieving with restraint"},
 {"id": "yudhishthira", "name": "King Yudhishthira", "aliases": ["Yudhishthira"],
  "description": "Male, 50 years old, medium wheat-brown skin, calm mature face, grave eyes, black hair mixed with grey, "
                 "a short neat beard with grey, cream, white and antique-gold royal garments; righteous, grave, regal"},
 {"id": "bhishma", "name": "Bhishma", "library_id": "std_bhishma"},
 {"id": "ashvamedha_horse", "name": "Ashvamedha horse",
  "description": "A magnificent white sacrificial horse of the Ashvamedha, realistic anatomy, a gold-embroidered cream "
                 "saddle cloth, a small golden plate on the forehead and marigold garlands"},
 {"id": "manipura_soldiers", "name": "Manipura soldiers", "aliases": ["soldiers", "ministers and brahmins"],
  "description": "Soldiers, ministers and brahmins of the Manipura court in green, maroon and gold, each a different face"},
 {"id": "hastinapura_court", "name": "Hastinapura court crowd", "aliases": ["priests", "royal court"],
  "description": "Priests and courtiers of Hastinapura in cream, white and saffron, each a different face"},
]

STAGE_SCENES = {"arjuna_adult": "all"}   # every scene with Arjuna uses the Ashvamedha-era Arjuna

# (speaker, line, visual, cast, shot, camera, beat, emotion)
ROWS = [
 ("N", "महाभारत का वह महान धनुर्धर, जिसके गांडीव की टंकार से बड़े-बड़े महारथियों के हृदय काँप उठते थे… आज स्वयं रणभूमि में गिर चुका था!",
  "Dusk on a dusty battlefield near Manipura: Arjuna falls backward to the ground, an arrow in his chest, his Gandiva bow slipping from his hand",
  ["arjuna"], "wide", "zoom_out", "hook", "tension"),
 ("N", "लेकिन उसे हराने वाला न कोई कौरव था, न कोई दानव, और न ही कोई देवता। वह था उसका अपना पुत्र—मणिपुर का राजा, बभ्रुवाहन!",
  "Low-angle view: the Gandiva bow lies in the dust in the foreground; far behind, King Babruvahana stands motionless with his bow lowered, a golden-lion standard behind him",
  ["babruvahana"], "low_angle", "tilt_up", "hook", "mystery"),
 ("N", "आखिर एक पुत्र ने अपने ही पिता पर बाण क्यों चलाया? और अर्जुन के प्राण लौटाने के लिए किसे सामने आना पड़ा? इस रहस्यमयी कथा का आरंभ होता है महाभारत के अश्वमेध यज्ञ से।",
  "A golden-lion battle standard and a broken arrow in the dust, smoke drifting across the setting sun over the battlefield",
  [], "wide", "zoom_in", "hook", "mystery"),
 ("N", "कुरुक्षेत्र युद्ध समाप्त हो चुका था। राजा युधिष्ठिर ने अपने राज्य की प्रतिष्ठा और सार्वभौम सत्ता स्थापित करने के लिए अश्वमेध यज्ञ का आयोजन किया।",
  "Grand courtyard of the Hastinapura palace at golden morning: King Yudhishthira stands before the sacred Ashvamedha fire with joined palms, priests of the royal court chanting around the altar",
  ["yudhishthira", "hastinapura_court"], "wide", "crane_up", "story", "reverence"),
 ("N", "यज्ञ का घोड़ा स्वतंत्र रूप से विभिन्न राज्यों में विचरण करने लगा। उसके पीछे-पीछे चल रहे थे स्वयं धनुर्धर अर्जुन, जिन्हें घोड़े की रक्षा करने और चुनौती देने वाले राजाओं का सामना करने का दायित्व सौंपा गया था।",
  "The white Ashvamedha horse trots out through the carved palace gate; Arjuna follows close behind it on foot, his Gandiva on his shoulder",
  ["ashvamedha_horse", "arjuna"], "medium", "dolly_follow", "story", "journey"),
 ("N", "चलते-चलते वह घोड़ा पहुँचा मणिपुर की धरती पर।",
  "Wide view over green hills, rivers and forest, the royal palace of Manipura in the distance; the white Ashvamedha horse small on the road below",
  ["ashvamedha_horse"], "wide", "pan_right", "story", "journey"),
 ("N", "मणिपुर के राजा बभ्रुवाहन को समाचार मिला कि उनके पिता अर्जुन उनके राज्य में आए हैं।",
  "Inside the Manipura palace hall: King Babruvahana on his throne lifts his head as kneeling Manipura soldiers bring the news",
  ["babruvahana", "manipura_soldiers"], "medium", "zoom_in", "story", "anticipation"),
 ("N", "बभ्रुवाहन आदरपूर्वक उनका स्वागत करने पहुँचे। उनके साथ ब्राह्मण भी थे।",
  "King Babruvahana walks out of the palace gate in royal dress with joined palms, ministers and brahmins carrying offerings behind him",
  ["babruvahana", "manipura_soldiers"], "medium", "zoom_in", "story", "respect"),
 ("N", "उनके हृदय में पिता के प्रति श्रद्धा थी, लेकिन अर्जुन को उनका यह व्यवहार स्वीकार नहीं हुआ। अर्जुन ने कठोर स्वर में कहा—",
  "Arjuna and King Babruvahana face each other for the first time on the road before the palace: the son bowing with joined palms, the father standing stiff and unsmiling",
  ["arjuna", "babruvahana"], "medium", "static", "story", "tension"),
 ("AR", "बभ्रुवाहन! क्या यही एक क्षत्रिय का धर्म है? मैं युधिष्ठिर के अश्वमेध के घोड़े की रक्षा करता हुआ यहाँ आया हूँ। यदि तुम अपने राज्य की स्वतंत्रता और अपना पराक्रम सिद्ध करना चाहते हो, तो मेरे सामने युद्ध करो!",
  "Low-angle close-up of Arjuna, eyes hard with displeasure, one hand gripping the Gandiva as he issues the challenge",
  ["arjuna"], "low_angle", "zoom_in", "twist", "tension"),
 ("N", "पिता के कठोर वचनों से बभ्रुवाहन दुविधा में पड़ गए।",
  "Close-up of King Babruvahana's troubled face, torn between reverence and pride, Manipura soldiers blurred behind him",
  ["babruvahana", "manipura_soldiers"], "close", "zoom_in", "story", "anxiety"),
 ("N", "तभी अर्जुन की पत्नी और नागराज की पुत्री उलूपी ने उन्हें युद्ध के लिए प्रेरित किया।",
  "Ulupi steps out of a soft blue mist at the edge of the palace garden, calm and regal, her serpent-motif jewellery glinting",
  ["ulupi"], "medium", "zoom_in", "twist", "mystery"),
 ("UL", "पुत्र! अपने पिता का सम्मान अपने स्थान पर है, लेकिन इस समय तुम्हारे सामने एक क्षत्रिय योद्धा की चुनौती है। उठो, अपना पराक्रम सिद्ध करो!",
  "Ulupi rests a hand on King Babruvahana's shoulder and speaks to him with quiet authority; he lifts his eyes, resolve forming",
  ["ulupi", "babruvahana"], "medium", "zoom_in", "story", "resolve"),
 ("N", "उलूपी के वचनों ने बभ्रुवाहन के भीतर सोए हुए योद्धा को जगा दिया। उन्होंने अपने रथ, धनुष और बाण सँभाले।",
  "Low-angle view: King Babruvahana steps up onto his chariot with his bow, his golden-lion standard unfurling in the wind above him",
  ["babruvahana"], "low_angle", "dolly_follow", "action", "resolve"),
 ("N", "मणिपुर का राजचिह्न लहराया, और पिता-पुत्र आमने-सामने आ खड़े हुए।",
  "Wide symmetrical view of the open battlefield: Arjuna on the left and King Babruvahana on his chariot on the right face each other, the white Ashvamedha horse held at the edge",
  ["arjuna", "babruvahana", "ashvamedha_horse"], "wide", "static", "action", "tension"),
 ("N", "रणभूमि में दोनों ओर से बाणों की वर्षा होने लगी।",
  "Extreme close-up of Arjuna's hand drawing the Gandiva's string to his cheek, an arrow nocked, dust in the air",
  ["arjuna"], "extreme_close", "zoom_in", "action", "anticipation"),
 ("N", "अर्जुन का अनुभव और बभ्रुवाहन की अद्भुत गति एक-दूसरे को चुनौती दे रहे थे।",
  "Arjuna and King Babruvahana loose arrows at each other across the battlefield, arrows crossing in mid-air, dust rising around both",
  ["arjuna", "babruvahana"], "wide", "pan_left", "action", "tension"),
 ("N", "अचानक बभ्रुवाहन का एक तीक्ष्ण बाण अर्जुन के कंधे में लगा। अर्जुन क्षणभर के लिए लड़खड़ा गए।",
  "An arrow from King Babruvahana strikes Arjuna's shoulder armour; Arjuna staggers half a step back, teeth set",
  ["arjuna", "babruvahana"], "medium", "zoom_in", "twist", "tension"),
 ("N", "फिर भी उन्होंने अपने पुत्र के कौशल की प्रशंसा की और युद्ध जारी रखा।",
  "Close-up of Arjuna steadying himself, a flicker of fatherly pride on his face as he looks across at his son",
  ["arjuna"], "close", "static", "story", "emotional"),
 ("N", "अर्जुन ने बभ्रुवाहन के रथ के घोड़ों को मार गिराया और उसका राजचिह्न काट दिया।",
  "Wide view: King Babruvahana's golden-lion standard falls, cut through by Arjuna's arrow, his chariot halted in a cloud of dust",
  ["babruvahana", "arjuna"], "wide", "static", "action", "tension"),
 ("N", "अब बभ्रुवाहन भी रथ से उतरकर पैदल युद्ध करने लगे।",
  "Ground-level view: King Babruvahana leaps down from his broken chariot, bow in hand, and advances on foot through the dust",
  ["babruvahana"], "low_angle", "dolly_follow", "action", "resolve"),
 ("N", "दोनों ओर से प्रचंड बाण चलने लगे।",
  "Arjuna and King Babruvahana face each other across the battlefield near Manipura, bows drawn, their arrows crossing dramatically through the air in the warm evening light",
  ["arjuna", "babruvahana"], "wide", "orbit", "climax", "tension"),
 ("N", "अंततः बभ्रुवाहन का एक शक्तिशाली बाण अर्जुन की छाती में जा लगा। महान धनुर्धर अर्जुन भूमि पर गिर पड़े!",
  "King Babruvahana's arrow strikes Arjuna's chest; Arjuna falls to the dusty ground, the Gandiva dropping beside him, his son frozen with the bow still raised",
  ["arjuna", "babruvahana"], "wide", "zoom_out", "climax", "tension"),
 ("N", "अपने पिता को धरती पर निश्चल देखकर बभ्रुवाहन भी शोक से मूर्छित हो गए।",
  "High view looking down: King Babruvahana collapses unconscious in the dust a few steps from Arjuna lying still",
  ["babruvahana", "arjuna"], "wide", "zoom_out", "story", "emotional"),
 ("N", "जब अर्जुन की पत्नी चित्रांगदा रणभूमि में पहुँचीं, तो अपने पति को धरती पर पड़ा देखकर उनका हृदय टूट गया।",
  "Queen Chitrangada arrives on the battlefield and sinks to her knees beside Arjuna lying still, her hands over her mouth",
  ["chitrangada", "arjuna"], "medium", "zoom_in", "climax", "emotional"),
 ("CH", "हे वीर! यह कैसी घड़ी आ गई? जिस पुत्र को मैंने तुम्हारी स्मृति के सहारे पाला, उसी के बाणों से आज तुम धरती पर पड़े हो!",
  "Close-up of Queen Chitrangada weeping with restraint as she looks down at her fallen husband",
  ["chitrangada"], "close", "zoom_in", "climax", "emotional"),
 ("N", "होश में आए बभ्रुवाहन ने भी अपने पिता की दशा देखी। उनके मन में पश्चात्ताप और शोक उमड़ पड़ा।",
  "Close-up of King Babruvahana, just regaining consciousness, staring at his fallen father in horror and grief",
  ["babruvahana"], "close", "zoom_in", "story", "emotional"),
 ("BB", "यदि मेरे पिता वापस नहीं उठे, तो मैं भी जीवित नहीं रहूँगा!",
  "King Babruvahana kneels beside Arjuna's body, gripping his father's hand, tears on his face",
  ["babruvahana", "arjuna"], "medium", "static", "climax", "emotional"),
 ("N", "तभी उलूपी आगे आईं।",
  "Ulupi walks forward through the settling dust toward King Babruvahana and Queen Chitrangada kneeling beside Arjuna",
  ["ulupi", "babruvahana", "chitrangada", "arjuna"], "medium", "zoom_in", "twist", "hope"),
 ("N", "उलूपी ने दोनों को धैर्य रखने के लिए कहा। उनके पास एक दिव्य मणि थी, जिससे अर्जुन को पुनर्जीवित किया जा सकता था।",
  "Close-up of Ulupi's open palm holding a radiant blue-golden gem, its soft glow lighting her calm face",
  ["ulupi"], "close", "zoom_in", "twist", "hope"),
 ("N", "उन्होंने वह मणि अर्जुन की छाती पर रखी।",
  "Ulupi gently places the radiant blue-golden Sanjivani gem on Arjuna's chest as he lies unconscious; King Babruvahana kneels nearby, devastated and hopeful, Queen Chitrangada close with tears in her eyes, soft divine light spreading from the gem",
  ["ulupi", "arjuna", "babruvahana", "chitrangada"], "medium", "zoom_in", "climax", "sacred"),
 ("N", "कुछ ही क्षणों में अर्जुन ने फिर से आँखें खोल दीं!",
  "Close-up of Arjuna opening his eyes, the gem's fading glow on his face",
  ["arjuna"], "close", "zoom_out", "climax", "release"),
 ("N", "बभ्रुवाहन ने राहत की साँस ली। पिता ने पुत्र को उठाकर गले लगा लिया।",
  "Arjuna embraces King Babruvahana on the battlefield; Queen Chitrangada watches with tears of relief",
  ["arjuna", "babruvahana", "chitrangada"], "medium", "orbit", "climax", "joy"),
 ("N", "लेकिन अर्जुन के मन में प्रश्न था—यह सब हुआ क्यों? तब उलूपी ने उस रहस्य से पर्दा उठाया।",
  "Arjuna turns to Ulupi with a questioning look; she meets his eyes, ready to explain",
  ["arjuna", "ulupi"], "medium", "static", "twist", "curiosity"),
 ("N", "कुरुक्षेत्र में भीष्म के वध के बाद वसुओं ने अर्जुन को शाप दिया था।",
  "Desaturated memory of Kurukshetra: Bhishma lies on a bed of arrows under a grey sky",
  ["bhishma"], "wide", "zoom_in", "twist", "contemplation"),
 ("N", "उलूपी ने बताया कि बभ्रुवाहन के हाथों अर्जुन का युद्ध में पराजित होना उसी शाप से मुक्ति का माध्यम बना।",
  "Close-up of Ulupi explaining softly in the subdued evening light",
  ["ulupi"], "close", "static", "twist", "wisdom"),
 ("N", "अर्थात यह युद्ध केवल पिता-पुत्र के पराक्रम की परीक्षा नहीं था; इसके पीछे एक गहरा दैवी रहस्य भी छिपा था।",
  "Arjuna listens to Ulupi, understanding dawning on his face, King Babruvahana beside him",
  ["arjuna", "ulupi", "babruvahana"], "medium", "zoom_in", "story", "realization"),
 ("N", "अर्जुन ने उलूपी की बात सुनी और बभ्रुवाहन को स्नेहपूर्वक अपने पास बुलाया। जिस रणभूमि में कुछ क्षण पहले बाणों की वर्षा हो रही थी, वहीं अब पिता और पुत्र एक-दूसरे के गले लगे थे।",
  "Wide view of the quiet battlefield at sunset: Arjuna and King Babruvahana stand together, Queen Chitrangada and Ulupi beside them",
  ["arjuna", "babruvahana", "chitrangada", "ulupi"], "wide", "zoom_out", "story", "warmth"),
 ("N", "अर्जुन ने बभ्रुवाहन को युधिष्ठिर के अश्वमेध यज्ञ में सम्मिलित होने के लिए आमंत्रित किया और फिर यज्ञ के घोड़े के पीछे अपनी यात्रा पर आगे बढ़ गए।",
  "Seen from behind, Arjuna walks away down the road after the white Ashvamedha horse into the golden evening",
  ["arjuna", "ashvamedha_horse"], "wide", "dolly_follow", "story", "journey"),
 ("N", "इस कथा से हमें सीख मिलती है कि वीरता केवल शत्रु को परास्त करने में नहीं, बल्कि धर्म, कर्तव्य और रिश्तों के कठिन प्रश्नों का सामना करने में भी है।",
  "The Gandiva bow and King Babruvahana's bow laid side by side on a stone at sunset",
  [], "close", "static", "lesson", "wisdom"),
 ("N", "कभी-कभी जीवन की सबसे बड़ी विजय किसी दूसरे को हराना नहीं, बल्कि सत्य को समझकर अपने प्रियजनों के साथ फिर से जुड़ना होती है।",
  "Two hands, a father's and a son's, clasped together in the warm evening light",
  [], "close", "zoom_in", "lesson", "warmth"),
 ("N", "यह थी अर्जुन और बभ्रुवाहन की अद्भुत कथा—जहाँ युद्ध में बाण जीते, लेकिन अंत में जीत प्रेम और सत्य की हुई। जय श्रीकृष्ण!",
  "Wide view of the white Ashvamedha horse on a hill road at sunset, the Manipura palace far behind",
  ["ashvamedha_horse"], "wide", "crane_up", "lesson", "peace"),
]

AI_CLIPS = {
 1: "Arjuna, a mature Indian warrior with long tied-back black hair, light stubble, bronze-gold armour over deep navy, falls backward onto a dusty battlefield at dusk, an arrow in his chest, the Gandiva bow slipping from his hand; slow motion from close to wide",
 12: "Ulupi, a regal Indian woman in deep teal and gold with serpent-motif jewellery, steps out of a soft blue mist at the edge of an ancient palace garden; subtle reveal through the mist, slow push-in",
 14: "King Babruvahana, a young Indian king in emerald-green and antique-gold armour, steps onto his ancient chariot with his bow as his golden-lion standard unfurls in the wind; low-angle tracking",
 17: "Arjuna and the young King Babruvahana loose arrows at each other across an ancient battlefield, arrows crossing in mid-air, dust rising; dynamic lateral tracking",
 18: "An arrow strikes Arjuna's shoulder armour; the mature warrior staggers half a step back, teeth set; follow the arrow to the impact",
 22: "Epic cinematic duel between Arjuna and Babruvahana: Arjuna, a mature Indian warrior with long tied-back black hair, subtle stubble, bronze-gold armor and deep navy clothing, wields the Gandiva bow; Babruvahana, his athletic 25-year-old son with emerald-green and antique-gold armor and a golden-lion standard; both face each other across an ancient battlefield near Manipura, arrows crossing dramatically through the air, dust in warm evening light; tragic and heroic, no gore; slow orbit",
 23: "Babruvahana's arrow strikes Arjuna's chest and the great archer falls to the dusty ground, the Gandiva dropping beside him; slow-motion impact, wide",
 31: "Ulupi gently places a radiant blue-golden Sanjivani jewel upon the unconscious Arjuna's chest; Babruvahana kneels nearby, devastated and hopeful; Chitrangada stands close, tears in her eyes; a gentle divine light spreads from the jewel, illuminating their faces and the surrounding dust; sacred and intimate, no lightning; slow dolly-in",
 33: "Arjuna embraces his son Babruvahana on the quiet battlefield as Chitrangada watches with tears of relief; slow circular dolly",
 38: "Arjuna and Babruvahana stand together on the quiet battlefield at sunset with Chitrangada and Ulupi beside them; wide emotional composition, slow pull back",
}

TITLE_HI = "अर्जुन बनाम बभ्रुवाहन: जब पुत्र ने पिता को युद्ध में हरा दिया | महाभारत की अद्भुत कथा"
TITLE_EN = "Arjuna vs Babruvahana: When a Son Defeated His Father | Mahabharata Story"
THUMB = "पुत्र ने पिता को हराया!"
DESCRIPTION = """क्या आपने कभी सोचा है कि महाभारत के महान धनुर्धर अर्जुन को उनके अपने पुत्र ने युद्ध में परास्त कर दिया था?

महाभारत के आश्वमेधिक पर्व में वर्णित अर्जुन और बभ्रुवाहन की यह कथा वीरता, धर्म, पिता-पुत्र के संबंध और एक रहस्यमयी शाप की अद्भुत कहानी है।

राजा युधिष्ठिर के अश्वमेध यज्ञ का घोड़ा जब मणिपुर पहुँचता है, तब अर्जुन का सामना अपने ही पुत्र बभ्रुवाहन से होता है। पिता की चुनौती, उलूपी की प्रेरणा और एक भीषण युद्ध के बाद अर्जुन रणभूमि में गिर पड़ते हैं।

लेकिन कहानी यहीं समाप्त नहीं होती।

अर्जुन के पुनर्जीवन के साथ एक ऐसा रहस्य सामने आता है, जो कुरुक्षेत्र के युद्ध में भीष्म के वध और वसुओं के शाप से जुड़ा हुआ है।

आखिर उलूपी ने बभ्रुवाहन को युद्ध के लिए क्यों प्रेरित किया? अर्जुन को पुनर्जीवित कैसे किया गया? और इस कथा से हमें क्या सीख मिलती है?

जानिए इस संपूर्ण सिनेमैटिक प्रस्तुति में।

📖 कथा-स्रोत: महाभारत, आश्वमेधिक पर्व — अर्जुन और बभ्रुवाहन का युद्ध, उलूपी द्वारा अर्जुन का पुनर्जीवन तथा वसुओं के शाप का प्रसंग। संवाद मूल कथा पर आधारित नाटकीय पुनर्लेखन हैं।

🙏 यदि आपको महाभारत, श्रीमद्भागवत महापुराण और भारतीय धर्मग्रंथों की ऐसी प्रामाणिक कथाएँ पसंद हैं, तो चैनल को Subscribe करें और वीडियो को अपने परिवार एवं मित्रों के साथ साझा करें।

💬 आपकी राय: क्या अर्जुन का अपने पुत्र को युद्ध के लिए ललकारना क्षत्रिय धर्म की दृष्टि से उचित था? अपनी राय कमेंट में अवश्य लिखें।

#Mahabharat #Arjuna #Babruvahana #महाभारत #सनातनधर्म #IndianMythology #HinduMythology #MahabharataStories"""
SOURCE = ("Mahabharata, Ashvamedhika Parva: Yudhishthira's sacrificial horse, guarded by Arjuna, reaches Manipura; King "
          "Babruvahana (son of Arjuna and Chitrangada) comes to welcome him humbly, Arjuna rebukes him and demands battle; "
          "Ulupi urges Babruvahana to fight; Babruvahana's arrow fells Arjuna and the son swoons; Chitrangada laments; "
          "Ulupi revives Arjuna with the Sanjivani gem and reveals it freed him from the Vasus' curse for slaying Bhishma; "
          "Arjuna invites Babruvahana to the Ashvamedha and follows the horse onward.")
