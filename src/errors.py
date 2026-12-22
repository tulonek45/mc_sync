class ConfigurationError(Exception):
    pass


class EulaError(Exception):
    def __init__(self, file_contents: str):
        self.file_contents = file_contents
        super().__init__("Minecraft server EULA has not been accepted.")
