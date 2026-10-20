"""2D asset library catalog (owner request 2026-10-20): reusable backgrounds and elements for every channel, generated in
every art style while the GPU is idle (services/assets.py, tools/asset_tick.py).

kind "background": a full-bleed environment plate with NO people (characters are added by the scene).
kind "element":    one subject, whole and centred on a plain light-grey studio background → transparent cut-out.
Pure data (importable from any env). Order = generation priority (most-used first).
"""

BACKGROUND_SUFFIX = ("Wide environment plate, no people, no characters, no animals, no text, empty scene ready for "
                     "characters, rich depth with foreground, midground and background")
ELEMENT_SUFFIX = ("Single subject, whole subject fully visible and centred, isolated on a plain flat light-grey studio "
                  "background, no ground scenery, no text, no border")

# category -> (kind, [(slug, subject text)])
CATALOG = {
    "village": ("background", [
        ("indian_village_day", "an ancient Indian village with mud huts, thatched roofs, a big banyan tree and a dirt path, morning light"),
        ("village_well_square", "an Indian village square around a stone well with clay pots, afternoon sun"),
        ("village_night", "an Indian village at night with oil lamps glowing in hut doorways under a starry sky"),
        ("farm_fields", "green paddy fields with a small farmer's hut and distant palm trees at sunrise"),
        ("village_pond", "a lotus pond beside a village with stone steps and a small shrine"),
    ]),
    "town": ("background", [
        ("ancient_bazaar", "a bustling ancient Indian bazaar street with colourful stalls and awnings, empty of people"),
        ("city_gates", "the grand stone gates of an ancient Indian city with carved towers"),
        ("royal_city_view", "a panoramic view of an ancient Indian royal city with palaces and temples"),
        ("modern_india_street", "a modern Indian city street with shops, signboards and parked scooters"),
        ("railway_station", "an Indian railway station platform with a waiting train"),
    ]),
    "palace": ("background", [
        ("throne_room", "a royal throne room with a golden throne, carved pillars and silk drapes"),
        ("palace_courtyard", "a palace courtyard with fountains, arches and potted plants"),
        ("palace_hall_lamps", "a long palace hall lit by oil lamps with marble floor"),
        ("palace_garden", "a royal palace garden with flowering trees and a pavilion"),
        ("queens_chamber", "an ornate queen's chamber with a canopy bed and jharokha windows"),
    ]),
    "temple": ("background", [
        ("temple_exterior", "an ancient Indian stone temple with a tall shikhara tower and steps"),
        ("temple_sanctum", "the inner sanctum of a Hindu temple with lamps, flowers and a stone altar"),
        ("temple_courtyard", "a temple courtyard with bells, pillared halls and a sacred tree"),
        ("hilltop_shrine", "a small hilltop shrine with fluttering flags at dawn"),
    ]),
    "hermitage": ("background", [
        ("forest_ashram", "a sage's forest ashram with a thatched hut, a fire altar and deer grazing far away"),
        ("riverside_ashram", "a hermitage beside a calm river with stone steps and banyan trees"),
        ("meditation_cave", "a mountain cave with a meditation seat and soft light from the entrance"),
    ]),
    "nature": ("background", [
        ("dense_forest", "a dense green forest with tall trees and sun rays through the canopy"),
        ("forest_clearing", "a peaceful forest clearing with flowers and a stream"),
        ("jungle_river", "a tropical jungle river with hanging vines"),
        ("himalaya_peaks", "snowy Himalayan peaks above clouds at sunrise"),
        ("desert_dunes", "a vast golden desert with rolling sand dunes at dusk"),
        ("cracked_desert", "a cracked barren desert land under a burning sky"),
        ("river_ghats", "an ancient river ghat with stone steps, small temples and boats on the river"),
        ("ocean_shore", "a rocky ocean shore with waves and a dramatic sky"),
        ("waterfall_valley", "a tall waterfall in a lush green valley"),
        ("night_sky_forest", "a forest at night under a full moon and stars"),
        ("monsoon_storm", "dark monsoon clouds and rain over a green landscape"),
    ]),
    "mythic": ("background", [
        ("swarga_heaven", "the celestial heaven Swarga with golden palaces on clouds"),
        ("kailash", "Mount Kailash with a serene snowy summit and a frozen lake"),
        ("patala_underworld", "the serpent underworld Patala with glowing gems and dark caverns"),
        ("cosmic_ocean", "the cosmic ocean of milk under a starry cosmic sky"),
        ("battlefield_kurukshetra", "a vast ancient battlefield with fallen banners and dust at sunset, no warriors"),
        ("demon_fortress", "a dark demon fortress on a cliff with fire and smoke"),
    ]),
    "modern": ("background", [
        ("classroom", "an Indian school classroom with desks and a blackboard"),
        ("office", "a modern office with desks and computers"),
        ("home_kitchen", "an Indian home kitchen with brass utensils"),
        ("living_room", "a modest Indian living room with a sofa and a window"),
        ("news_studio", "a modern television news studio set"),
        ("hospital_ward", "a clean hospital ward"),
    ]),
    "people": ("element", [
        ("villager_man", "an Indian villager man in a dhoti and turban walking"),
        ("villager_woman_pot", "an Indian village woman in a sari carrying a water pot on her head"),
        ("farmer_plough", "an Indian farmer with a wooden plough"),
        ("sadhu", "a wandering sadhu with a staff and saffron robes"),
        ("soldier_spear", "an ancient Indian soldier with a spear and shield"),
        ("royal_guard", "a royal palace guard with a sword and turban"),
        ("merchant", "an ancient Indian merchant with a cloth bundle"),
        ("children_playing", "two Indian village children playing"),
        ("musician_drum", "a folk musician playing a dhol drum"),
        ("dancer", "a classical Indian dancer in a pose"),
        ("priest", "a temple priest holding an aarti lamp"),
        ("courtier", "a royal courtier in silk robes bowing"),
        ("modern_man", "a modern Indian man in a shirt and trousers"),
        ("modern_woman", "a modern Indian woman in a kurta"),
        ("student", "an Indian school student with a backpack"),
        ("crowd_devotees", "a small group of devotees with folded hands"),
    ]),
    "animals": ("element", [
        ("cow", "an Indian cow with a bell"), ("bull_nandi", "a white bull"), ("elephant", "an Indian elephant"),
        ("horse", "a white horse"), ("deer", "a spotted deer"), ("peacock", "a peacock with open tail feathers"),
        ("monkey", "a langur monkey"), ("tiger", "a Bengal tiger"), ("lion", "a lion"), ("cobra", "a raised cobra"),
        ("parrot", "a green parrot"), ("crow", "a crow"), ("eagle", "an eagle with spread wings"), ("dog", "a village dog"),
        ("goat", "a goat"), ("camel", "a camel"), ("swan", "a white swan"), ("fish", "a golden fish"),
    ]),
    "trees_nature": ("element", [
        ("banyan_tree", "a large banyan tree with aerial roots"), ("peepal_tree", "a peepal tree"),
        ("palm_tree", "a coconut palm tree"), ("mango_tree", "a mango tree with fruits"),
        ("bamboo_cluster", "a cluster of bamboo"), ("lotus_flowers", "pink lotus flowers with leaves"),
        ("rock_boulder", "a large rock boulder"), ("flowering_bush", "a flowering bush"), ("tulsi_plant", "a tulsi plant in a pot"),
    ]),
    "vehicles": ("element", [
        ("bullock_cart", "a wooden bullock cart with two bulls"), ("chariot", "an ornate ancient war chariot with horses"),
        ("palanquin", "a royal palanquin"), ("river_boat", "a wooden river boat"), ("wooden_ship", "an ancient wooden sailing ship"),
        ("bicycle", "a bicycle"), ("auto_rickshaw", "an Indian auto-rickshaw"), ("bus", "an Indian bus"), ("car", "a car"),
        ("train", "an Indian passenger train engine"), ("motorbike", "a motorbike"), ("tractor", "a farm tractor"),
    ]),
    "props": ("element", [
        ("clay_hut", "a clay hut with a thatched roof"), ("village_well", "a stone village well"), ("diya_lamps", "lit clay diya lamps"),
        ("yajna_fire", "a sacred fire altar with flames"), ("golden_throne", "a golden royal throne"), ("clay_pots", "clay pots"),
        ("bow_arrows", "a bow with a quiver of arrows"), ("mace_gada", "a golden mace"), ("trident", "a trident"),
        ("conch_shell", "a white conch shell"), ("market_stall", "a market stall with vegetables"),
        ("temple_bell", "a brass temple bell"), ("books_scrolls", "palm-leaf manuscripts and scrolls"),
    ]),
}

VARIANTS = 2  # renders per (style, subject): different seeds, so scenes do not all reuse one picture
SIZES = {"background": (768, 1344), "element": (1024, 1024)}
