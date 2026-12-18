"""Architecture of a vision model, read from its registered name only.

The model page groups models without a recorded parent by this key ("Same
architecture"). The key comes from the name; it is not a recorded fact. Rules:

* Patterns are tried in order, most specific first. The first match wins.
* The size is part of the key: ``resnet50`` is not ``resnet101``. Wide ResNet,
  ResNeXt, Res2Net and VOneNet are not ResNet.
* A word must start the name or follow a non-letter, so ``evresnet_50`` and
  ``artResNet18`` give no key. Known modified forms (BiT, anti-aliased,
  spiking networks) also give no key: no answer is better than a doubtful one.
* Keys contain no spaces, hyphens or underscores, so that they compare with a
  recorded parent name normalized by ``repository._parent_name_key``.
* Only the vision domain has keys; another domain gives ``None``.
"""
import re
from collections import namedtuple
from functools import lru_cache

Architecture = namedtuple('Architecture', 'key label')

_SEP = r'[ _-]?'
_START = r'(?<![a-z])'
_RESNET_DEPTHS = r'(18|34|50|101|152|200)'
_CONVNEXT_SIZES = r'(atto|femto|pico|nano|tiny|small|base|large|xlarge|xxlarge)'
_SIZE_LETTERS = {'t': 'tiny', 's': 'small', 'b': 'base', 'l': 'large', 'h': 'huge', 'g': 'giant'}
_SIZE_SHORT = {'tiny': 'Ti', 'small': 'S', 'base': 'B', 'large': 'L', 'huge': 'H', 'giant': 'g'}

# Names that contain an architecture word but change the architecture.
_NO_ANSWER = re.compile(_START + r'(bit[_-]|antiali|seresnext|eicircuit|videoswin|vit_relpos)|snn(?![a-z])')


def _size(value):
    value = value.lower()
    return _SIZE_LETTERS.get(value, value)


def _vit(prefix, label):
    def build(match):
        size = _size(match[1])
        return (f'{prefix}{_SIZE_SHORT[size].lower()}{match[2]}',
                f'{label}-{_SIZE_SHORT[size]}/{match[2]}')
    return build


_PATTERNS = (
    (_START + r'wide' + _SEP + r'resnet' + _SEP + r'(\d+)(?:' + _SEP + r'(\d+))?(?!\d)',
     lambda m: ('wideresnet' + m[1] + (m[2] or ''),
                f'Wide ResNet-{m[1]}' + (f'-{m[2]}' if m[2] else ''))),
    (_START + r'vone' + _SEP + r'resnet' + _SEP + r'50(?!\d)', lambda m: ('voneresnet50', 'VOneNet (ResNet-50)')),
    (_START + r'vone' + _SEP + r'alexnet', lambda m: ('vonealexnet', 'VOneNet (AlexNet)')),
    (_START + r'vone' + _SEP + r'cornet' + _SEP + r's(?![a-z])', lambda m: ('vonecornets', 'VOneNet (CORnet-S)')),
    (_START + r'vone', lambda m: None),
    (_START + r'res2net' + _SEP + r'(\d+)(?!\d)', lambda m: ('res2net' + m[1], f'Res2Net-{m[1]}')),
    (_START + r'resnext' + _SEP + r'(\d+)(?:' + _SEP + r'(\d+x\d+d))?(?![\dx])',
     lambda m: ('resnext' + m[1] + (m[2] or ''), f'ResNeXt-{m[1]}' + (f' {m[2]}' if m[2] else ''))),
    (_START + r'cornet' + _SEP + r'(s|z|rt)(?![a-z])',
     lambda m: ('cornet' + m[1], f'CORnet-{m[1].upper()}')),
    (_START + r'alexnet', lambda m: ('alexnet', 'AlexNet')),
    (_START + r'resnet' + _SEP + _RESNET_DEPTHS + r'(?!\d)', lambda m: ('resnet' + m[1], f'ResNet-{m[1]}')),
    (r'(?<![a-z0-9])r' + _RESNET_DEPTHS + r'(?![\da-z])', lambda m: ('resnet' + m[1], f'ResNet-{m[1]}')),
    (_START + r'vgg' + _SEP + r'(11|13|16|19)(?!\d)(' + _SEP + r'bn(?![a-z]))?',
     lambda m: ('vgg' + m[1] + ('bn' if m[2] else ''), f'VGG-{m[1]}' + ('-BN' if m[2] else ''))),
    (_START + r'densenet' + _SEP + r'(121|161|169|201|264)(?!\d)', lambda m: ('densenet' + m[1], f'DenseNet-{m[1]}')),
    (_START + r'convnext' + _SEP + r'v2' + _SEP + _CONVNEXT_SIZES + r'(?![a-z])',
     lambda m: ('convnextv2' + m[1], f'ConvNeXt V2-{m[1].capitalize()}')),
    (_START + r'convnext' + _SEP + _CONVNEXT_SIZES + r'(?![a-z])',
     lambda m: ('convnext' + m[1], 'ConvNeXt-' + {'xlarge': 'XLarge', 'xxlarge': 'XXLarge'}.get(
         m[1], m[1].capitalize()))),
    (_START + r'(?:efficientnet|effnet)' + _SEP + r'v2', lambda m: None),
    (_START + r'(?:efficientnet|effnet)' + _SEP + r'b(\d)(?!\d)', lambda m: ('efficientnetb' + m[1], f'EfficientNet-B{m[1]}')),
    (_START + r'inception' + _SEP + r'resnet', lambda m: None),
    (_START + r'inception' + _SEP + r'v([1-4])(?!\d)', lambda m: ('inceptionv' + m[1], f'Inception v{m[1]}')),
    (_START + r'mobilenet' + _SEP + r'v2(?:' + _SEP + r'(\d)[_.](\d+)(?!\d))?',
     lambda m: ('mobilenetv2' + (f'x{m[1]}.{m[2]}' if m[1] else ''),
                'MobileNet V2' + (f' {m[1]}.{m[2]}' if m[1] else ''))),
    (_START + r'mobilenet' + _SEP + r'v3' + _SEP + r'(small|large)(?![a-z])',
     lambda m: ('mobilenetv3' + m[1], f'MobileNet V3-{m[1].capitalize()}')),
    (_START + r'shufflenet' + _SEP + r'v2' + _SEP + r'x(\d)[_.](\d)(?!\d)',
     lambda m: (f'shufflenetv2x{m[1]}.{m[2]}', f'ShuffleNet V2 x{m[1]}.{m[2]}')),
    (_START + r'deit' + _SEP + r'(3)?' + _SEP + r'(tiny|small|base|large|huge)(?![a-z])',
     lambda m: ('deit' + (m[1] or '') + m[2],
                ('DeiT III' if m[1] else 'DeiT') + f'-{_SIZE_SHORT[m[2]]}')),
    (_START + r'swin' + _SEP + r'(tiny|small|base|large|t|s|b|l)(?![a-z])',
     lambda m: ('swin' + _size(m[1]), f'Swin-{_SIZE_SHORT[_size(m[1])]}')),
    (_START + r'vit' + _SEP + r'(tiny|small|base|large|huge|giant|t|s|b|l|h|g)' + _SEP
     + r'(?:patch)?(8|14|16|32)(?!\d)', _vit('vit', 'ViT')),
)
_COMPILED = tuple((re.compile(pattern), build) for pattern, build in _PATTERNS)


@lru_cache(maxsize=8192)  # pure; a page compares the name with every public model
def architecture_for_name(name, domain='vision'):
    """Return the ``Architecture(key, label)`` that the model name gives, or ``None``."""
    if not name or (domain or '').strip().lower() != 'vision':
        return None
    text = name.strip().lower()
    if _NO_ANSWER.search(text):
        return None
    for pattern, build in _COMPILED:
        match = pattern.search(text)
        if match:
            result = build(match)
            return Architecture(*result) if result else None
    return None
