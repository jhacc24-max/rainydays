import ee

PROJECT_ID = 'mi-earth-engine-project' 

try:
    # 1. Inicializar Earth Engine
    ee.Initialize(project=PROJECT_ID)
    print("Conexión con el proyecto inicializada correctamente.\n")

    # 2. Consultar colección de IMERG (Precipitación GPM V06)
    imerg_collection = ee.ImageCollection("NASA/GPM_L3/IMERG_V06")
    imerg_count = imerg_collection.filterDate('2023-01-01', '2023-01-05').size().getInfo()
    print(f"✅ Conexión con IMERG correcta. Imágenes encontradas: {imerg_count}")

    # 3. Consultar colección de GOES-16 (MCMIPF)
    goes_collection = ee.ImageCollection("NOAA/GOES/16/MCMIPF")
    goes_count = goes_collection.filterDate('2023-01-01', '2023-01-02').size().getInfo()
    print(f"✅ Conexión con GOES-16 correcta. Imágenes encontradas: {goes_count}")

except Exception as e:
    print(f"❌ Error durante la verificación: {e}")