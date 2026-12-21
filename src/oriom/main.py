from oriom.Inputs_run import prepare_config
from oriom import runner


def main(files: list[str], address_use: list[str]) -> None:
    """Prepare and execute ORIOM simulations"""

    if len(files) != len(address_use):
        raise ValueError("Files and address_use must have the same length")

    for file_name, address in zip(files, address_use):
        # Prepare configuration
        config = prepare_config(
            file_name=file_name,
            address_use=address,
        )
        

        # Execute simulation
        runner.run(config)


if __name__ == "__main__":

    files = ["form_template"]
    address_use = ["."]

    main(
        files=files,
        address_use=address_use,
    )
