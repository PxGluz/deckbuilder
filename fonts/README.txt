Drop Roboto .ttf files in this folder for exact text output.

The card templates render their text in Roboto, which is free (Apache 2.0):
    https://fonts.google.com/specimen/Roboto

Exactly five files are needed -- copy them from the download's static/
folder. Anything you skip falls back to Arial and the Card Maker warns you
which were substituted:

    Roboto-Regular.ttf              Type, Artist Name, Counter
    Roboto-Medium.ttf               Name, Effect Text, Trigger Effect
    Roboto-Bold.ttf                 Power
    Roboto_Condensed-Bold.ttf       Card Number, rarity letters, Block Number
    Roboto_Condensed-Black.ttf      the C / P rarity letters

Google Fonts now names the condensed faces with an underscore
("Roboto_Condensed-Bold.ttf"); older bundles use "RobotoCondensed-Bold.ttf".
Either spelling is accepted, so no renaming is needed.

You do NOT need the variable fonts (Roboto-VariableFont_wdth,wght.ttf), any
italics, or the other weights -- the templates never use them.

Photoshop lists "MyriadPro-Regular" in every text layer, but only as a
fallback entry -- it is never the font actually used, so you do not need it.

EurostileCondensedBQ-Bold (commercial) is used ONLY for the fixed
CHARACTER / LEADER / EVENT / STAGE logos. Those strings never change, so the
renderer keeps the version already rasterised inside the PSD and never needs
the font.
