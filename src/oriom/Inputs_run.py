from oriom.inputs.Configuration import ConfigRun

def prepare_config(file_name, address_use):
    DEFAULT_CONFIG = ConfigRun(
        STATISTICAL_CHART=False,
        DIFF_DISTANCE=False,
        DIFF_KM_DISTANCE=5,
        KM_MOTHER_VESSEL=5,
        VESSEL_DIST_REDUCED_LIST=[],
        FUEL_TO_ADD = {},
        MOBILISATION_TO_ADD={},
        ENERGY_AVAILABILITY_CALCULATION=True,
        ENERGY_STATISTICAL_CALCULATION=False,
        PROJECT_NAME=file_name,
        BASEFILES_FROM_EXCEL=False,
        EXCEL_FILE_PATH=address_use,
        SOURCE_PATH_SHAREPOINT="",
        FORM_NAME=file_name+'.xlsx',
        TIME_FAIL_OP_IMMEDIATELY=24,
        ST = False,
        DIRS_OVERWRITE_PATH = r''
    )

    return DEFAULT_CONFIG