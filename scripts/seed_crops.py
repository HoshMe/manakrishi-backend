"""
Seed comprehensive crop categories and varieties for India.
Run: docker compose -f docker-compose.dev.yml exec web python scripts/seed_crops.py
"""
import os, sys, django
sys.path.insert(0, '/app')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from marketplace.models import CropCategory, CropVariety

CROPS = {
    'Cereals & Millets': {
        'slug': 'cereals-millets', 'order': 1,
        'varieties': [
            ('Paddy (Kharif)', 'Dhan'), ('Paddy (Rabi)', 'Rabi Dhan'), ('Wheat', 'Gehun'),
            ('Maize', 'Makka'), ('Sorghum (Jowar)', 'Jowar'), ('Pearl Millet (Bajra)', 'Bajra'),
            ('Finger Millet (Ragi)', 'Ragi'), ('Foxtail Millet', 'Kangni'),
            ('Barnyard Millet', 'Sanwa'), ('Kodo Millet', 'Kodon'),
            ('Little Millet', 'Kutki'), ('Barley', 'Jau'), ('Oats', 'Jai'),
        ]
    },
    'Pulses & Legumes': {
        'slug': 'pulses-legumes', 'order': 2,
        'varieties': [
            ('Chickpea (Chana)', 'Chana'), ('Pigeon Pea (Tur/Arhar)', 'Arhar'),
            ('Lentil (Masoor)', 'Masoor'), ('Green Gram (Moong)', 'Moong'),
            ('Black Gram (Urad)', 'Urad'), ('Kidney Beans (Rajma)', 'Rajma'),
            ('Cowpea (Lobia)', 'Lobia'), ('Horse Gram (Kulthi)', 'Kulthi'),
            ('Field Pea (Matar)', 'Matar'), ('Moth Bean', 'Moth'),
            ('Soybean', 'Soyabean'), ('Groundnut', 'Moongfali'),
        ]
    },
    'Oilseeds': {
        'slug': 'oilseeds', 'order': 3,
        'varieties': [
            ('Mustard', 'Sarson'), ('Rapeseed', 'Toria'), ('Sunflower', 'Surajmukhi'),
            ('Sesame (Til)', 'Til'), ('Linseed (Alsi)', 'Alsi'), ('Castor', 'Arandi'),
            ('Safflower (Kardi)', 'Kardi'), ('Niger Seed', 'Ramtil'),
            ('Coconut', 'Nariyal'), ('Palm Oil', 'Tal'),
        ]
    },
    'Vegetables': {
        'slug': 'vegetables', 'order': 4,
        'varieties': [
            ('Tomato', 'Tamatar'), ('Onion', 'Pyaz'), ('Potato', 'Aloo'),
            ('Brinjal (Baingan)', 'Baingan'), ('Okra (Bhindi)', 'Bhindi'),
            ('Cauliflower', 'Phool Gobhi'), ('Cabbage', 'Patta Gobhi'),
            ('Broccoli', 'Hari Gobhi'), ('Carrot', 'Gajar'), ('Radish', 'Mooli'),
            ('Beetroot', 'Chukandar'), ('Spinach', 'Palak'), ('Fenugreek (Methi)', 'Methi'),
            ('Coriander', 'Dhaniya'), ('Bitter Gourd (Karela)', 'Karela'),
            ('Bottle Gourd (Lauki)', 'Lauki'), ('Ridge Gourd (Turai)', 'Turai'),
            ('Snake Gourd', 'Chichinda'), ('Pumpkin', 'Kaddu'), ('Cucumber', 'Kheera'),
            ('Capsicum', 'Shimla Mirch'), ('Green Chilli', 'Hari Mirch'),
            ('Garlic', 'Lahsun'), ('Ginger', 'Adrak'), ('Turmeric', 'Haldi'),
            ('Drumstick (Moringa)', 'Sahjan'), ('Cluster Beans (Guar)', 'Guar'),
            ('French Beans', 'Sem'), ('Peas', 'Matar'), ('Sweet Corn', 'Meetha Makka'),
            ('Colocasia (Arbi)', 'Arbi'), ('Yam (Suran)', 'Suran'),
        ]
    },
    'Fruits': {
        'slug': 'fruits', 'order': 5,
        'varieties': [
            ('Mango', 'Aam'), ('Banana', 'Kela'), ('Papaya', 'Papita'),
            ('Guava', 'Amrood'), ('Pomegranate', 'Anar'), ('Grapes', 'Angoor'),
            ('Watermelon', 'Tarbooz'), ('Muskmelon', 'Kharbooja'),
            ('Orange', 'Santra'), ('Lemon', 'Nimbu'), ('Lime', 'Kagzi Nimbu'),
            ('Mosambi (Sweet Lime)', 'Mosambi'), ('Apple', 'Seb'), ('Pear', 'Nashpati'),
            ('Plum', 'Aloo Bukhara'), ('Peach', 'Aadoo'), ('Apricot', 'Khubani'),
            ('Strawberry', 'Strawberry'), ('Pineapple', 'Ananas'),
            ('Jackfruit', 'Kathal'), ('Litchi', 'Litchi'), ('Custard Apple', 'Sitaphal'),
            ('Sapota (Chikoo)', 'Chikoo'), ('Fig', 'Anjeer'), ('Jamun', 'Jamun'),
            ('Amla (Indian Gooseberry)', 'Amla'), ('Tamarind', 'Imli'),
        ]
    },
    'Cash Crops': {
        'slug': 'cash-crops', 'order': 6,
        'varieties': [
            ('Sugarcane', 'Ganna'), ('Cotton', 'Kapas'), ('Jute', 'Jute'),
            ('Tobacco', 'Tambaku'), ('Rubber', 'Rubber'), ('Coffee', 'Coffee'),
            ('Tea', 'Chai'), ('Cocoa', 'Cocoa'), ('Vanilla', 'Vanilla'),
        ]
    },
    'Spices & Condiments': {
        'slug': 'spices', 'order': 7,
        'varieties': [
            ('Black Pepper', 'Kali Mirch'), ('Cardamom', 'Elaichi'),
            ('Clove', 'Laung'), ('Cinnamon', 'Dalchini'), ('Nutmeg', 'Jaiphal'),
            ('Cumin (Jeera)', 'Jeera'), ('Coriander Seeds', 'Dhaniya'),
            ('Fennel (Saunf)', 'Saunf'), ('Fenugreek Seeds', 'Methi Dana'),
            ('Ajwain (Carom)', 'Ajwain'), ('Mustard Seeds', 'Rai'),
            ('Red Chilli', 'Lal Mirch'), ('Asafoetida (Hing)', 'Hing'),
            ('Bay Leaf', 'Tej Patta'), ('Saffron', 'Kesar'),
        ]
    },
    'Flowers & Horticulture': {
        'slug': 'flowers', 'order': 8,
        'varieties': [
            ('Rose', 'Gulab'), ('Marigold', 'Genda'), ('Jasmine', 'Chameli'),
            ('Chrysanthemum', 'Guldaudi'), ('Tuberose', 'Rajnigandha'),
            ('Lotus', 'Kamal'), ('Sunflower (Ornamental)', 'Surajmukhi'),
            ('Gladiolus', 'Gladiolus'), ('Orchid', 'Orchid'),
        ]
    },
    'Fodder & Forage': {
        'slug': 'fodder', 'order': 9,
        'varieties': [
            ('Napier Grass', 'Napier'), ('Berseem', 'Berseem'),
            ('Lucerne (Alfalfa)', 'Rijka'), ('Sorghum Fodder', 'Jowar Chara'),
            ('Maize Fodder', 'Makka Chara'), ('Cowpea Fodder', 'Lobia Chara'),
            ('Oat Fodder', 'Jai Chara'), ('Subabul', 'Subabul'),
        ]
    },
    'Plantation Crops': {
        'slug': 'plantation', 'order': 10,
        'varieties': [
            ('Arecanut (Supari)', 'Supari'), ('Cashew', 'Kaju'),
            ('Coconut', 'Nariyal'), ('Oil Palm', 'Tal'),
            ('Betel Leaf (Paan)', 'Paan'), ('Bamboo', 'Baans'),
            ('Eucalyptus', 'Safeda'), ('Teak', 'Sagwan'),
        ]
    },
}

created_cats = 0
created_vars = 0

for cat_name, data in CROPS.items():
    cat, created = CropCategory.objects.get_or_create(
        slug=data['slug'],
        defaults={'name': cat_name, 'order': data['order'], 'is_active': True}
    )
    if not created:
        cat.name = cat_name
        cat.order = data['order']
        cat.save()
    else:
        created_cats += 1

    for i, (name, local_name) in enumerate(data['varieties']):
        _, v_created = CropVariety.objects.get_or_create(
            category=cat, name=name,
            defaults={'local_name': local_name, 'is_active': True}
        )
        if v_created:
            created_vars += 1

print(f"Done. Created {created_cats} categories, {created_vars} varieties.")
print(f"Total: {CropCategory.objects.count()} categories, {CropVariety.objects.count()} varieties.")
